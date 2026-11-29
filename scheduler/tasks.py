"""Discovery, post generation and scheduled publishing loop."""
import asyncio
import html
import logging
import random
import re
import tempfile
from collections import defaultdict
from pathlib import Path

from aiogram.exceptions import TelegramAPIError
from openai import OpenAIError
import aiohttp
from PIL import Image

from poster_generator import ROOT as PROJECT_ROOT, render_news, render_repository

log = logging.getLogger(__name__)
MAX_POSTS_PER_CATEGORY_PER_HOUR = 3


def _plain_html(text: str) -> str:
    # Keep the generator's supported tags only; escape malformed or arbitrary HTML.
    text = re.sub(r"<(?!/?(?:b|i)\b)[^>]*>", "", text, flags=re.I)
    return text


class Tasks:
    def __init__(self, settings, db, github, telegram, analyzer, publisher, rss=None):
        self.settings, self.db = settings, db
        self.github, self.telegram, self.analyzer, self.publisher = github, telegram, analyzer, publisher
        self.rss = rss
        self._stop = asyncio.Event()
        self.contexts: dict[str, list[dict]] = defaultdict(list)
        self._repository_layout_index = 0

    async def _discover(self):
        try:
            repos = await self.github.search(min_stars=self.settings.min_repository_stars)
            for repo in repos:
                self.db.add_repository(repo, "github_search")
        except Exception:
            log.exception("GitHub discovery failed")

        if self.rss:
            try:
                await self.rss.fetch_new(self.db)
            except Exception:
                log.exception("RSS discovery failed")

        try:
            messages = await self.telegram.fetch_messages(self.db)
            for message in messages:
                for link in message["links"]:
                    repo = await self.github.get_repository(link)
                    if repo:
                        self.db.add_repository(repo, f"telegram:{message['channel']}")
                        self.contexts[repo["url"]].append({"channel": message["channel"], "url": message["url"], "text": message["text"][:2000]})
                self.db.mark_message_processed(message["channel"], message["message_id"])
        except Exception:
            log.exception("Telegram discovery failed")

    async def _publish_next(self, category: str | None = None) -> str | None:
        """Publish one pending item, optionally restricted to news or repositories."""
        if category in (None, "news"):
            for article in self.db.pending_rss_articles(limit=40):
                try:
                    post = _plain_html(await self.analyzer.generate_news_post(article))
                    body = post.split("\n\n📰 Источник:", 1)[0].strip()
                    news_text = f"{article['title']} {article.get('summary', '')}".lower()
                    if "github" in news_text:
                        tags = "#news #github"
                    elif any(term in news_text for term in ("cyber", "security", "vulnerability", "уязвим")):
                        tags = "#news #cybersecurity"
                    elif any(term in news_text for term in ("artificial intelligence", "machine learning", "generative ai", " llm", "искусственн")):
                        tags = "#news #ai"
                    else:
                        tags = "#news #tech"
                    poster_article = dict(article)
                    poster_body = html.unescape(re.sub(r"<[^>]*>", "", body)).strip()
                    sentences = [line.strip() for line in re.split(r"(?<=[.!?])\s+", poster_body) if line.strip()]
                    poster_article["headline_ru"] = sentences[0][:180] if sentences else article["title"]
                    poster_article["summary"] = " ".join(sentences[1:]) or article.get("summary", "")
                    signature = await self.publisher.channel_signature()
                    caption_suffix = (
                        f"\n\n📰 {html.escape(article['source'])}\n"
                        f'<a href="{html.escape(article["url"], quote=True)}">Оригинал новости</a>'
                        f"\n\n{tags}{signature}"
                    )
                    caption = self._fit_caption(body, caption_suffix)
                    with tempfile.TemporaryDirectory(prefix="github-radar-news-") as temp_dir:
                        temp_path = Path(temp_dir)
                        image_path = await self._download_image(article.get("image_url"), temp_path, "source-image")
                        if image_path:
                            poster_article["image_path"] = str(image_path)
                        poster_path = render_news(poster_article, temp_path / "news-poster.png")
                        message_id = await self.publisher.publish_photo(poster_path, caption)
                    self.db.publish_rss_article(article["url"])
                    log.info("Published RSS article from %s: %s (message %s)", article["source"], article["title"], message_id)
                    return "news"
                except (OpenAIError, aiohttp.ClientError, asyncio.TimeoutError, TelegramAPIError, ValueError):
                    log.exception("Failed to process RSS article %s", article.get("url"))
                except Exception:
                    log.exception("Unexpected RSS article processing failure for %s", article.get("url"))

        if category in (None, "repository"):
            candidates = self.db.pending_repositories(
                limit=40, min_stars=self.settings.min_repository_stars
            )
            for repo in candidates:
                if self.db.is_published(repo["url"]):
                    continue
                try:
                    # No relevance scoring in this mode: generate and publish a post
                    # for the next repository above the configured star threshold.
                    release_date = await self.github.latest_release_date(repo["url"])
                    if release_date:
                        repo["release_date"] = release_date
                    post = _plain_html(await self.analyzer.generate_post(repo, self.contexts.get(repo["url"])))
                    body = post.split("\n\n━━━━━━━━━━━━━━", 1)[0].strip()
                    signature = await self.publisher.channel_signature()
                    url = html.escape(repo["url"], quote=True)
                    caption_suffix = (
                        f'\n\n<a href="{url}">🔗 Открыть репозиторий</a>'
                        f"\n\n#github #opensource{signature}"
                    )
                    caption = self._fit_caption(body, caption_suffix)
                    layouts = ("manga", "minimal")
                    layout = layouts[self._repository_layout_index % len(layouts)]
                    self._repository_layout_index += 1
                    with tempfile.TemporaryDirectory(prefix="github-radar-repo-") as temp_dir:
                        temp_path = Path(temp_dir)
                        avatar_path = await self._download_image(repo.get("owner_avatar_url"), temp_path, "repo-avatar")
                        if avatar_path:
                            repo["logo_path"] = str(avatar_path)
                        poster_path = render_repository(repo, layout, temp_path / "repository-poster.png")
                        message_id = await self.publisher.publish_photo(poster_path, caption)
                    self.db.publish(repo["url"], post, message_id)
                    return "repository"
                except (OpenAIError, aiohttp.ClientError, asyncio.TimeoutError, TelegramAPIError, ValueError):
                    log.exception("Failed to process repository %s", repo.get("url"))
                except Exception:
                    log.exception("Unexpected repository processing failure for %s", repo.get("url"))
        log.info("No pending item found for category %s", category or "any")
        return None

    @staticmethod
    def _fit_caption(body: str, suffix: str) -> str:
        # Telegram photo captions are limited to 1024 characters; leave margin
        # for multi-byte characters and preserve source/link/hashtags/signature.
        available = 950 - len(suffix)
        if available < 80:
            raise ValueError("Caption footer exceeds Telegram's photo caption limit")
        if len(body) > available:
            body = body[:available - 1].rsplit(" ", 1)[0].rstrip() + "…"
        return body + suffix

    @staticmethod
    async def _download_image(url: str | None, directory: Path, name: str) -> Path | None:
        if not url or not url.startswith(("https://", "http://")):
            return None
        destination = directory / f"{name}.img"
        try:
            timeout = aiohttp.ClientTimeout(total=18)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    response.raise_for_status()
                    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                    if not content_type.startswith("image/"):
                        log.info("Ignoring non-image media URL %s (%s)", url, content_type or "unknown type")
                        return None
                    if response.content_length and response.content_length > 8 * 1024 * 1024:
                        log.warning("Skipping image larger than 8 MB: %s", url)
                        return None
                    data = await response.content.read(8 * 1024 * 1024 + 1)
                    if len(data) > 8 * 1024 * 1024:
                        log.warning("Skipping image larger than 8 MB: %s", url)
                        return None
            destination.write_bytes(data)
            with Image.open(destination) as image:
                image.verify()
            return destination
        except Exception as exc:
            log.warning("Could not load poster image %s: %s", url, exc)
            return None

    async def cycle(self):
        """Run one discovery pass and publish one post, for manual callers."""
        await self._discover()
        return await self._publish_next() is not None

    async def run_forever(self):
        loop = asyncio.get_running_loop()
        discovery_interval = self.settings.post_interval_minutes * 60
        next_discovery = 0.0
        next_post = 0.0
        recent_posts: list[tuple[float, str]] = []
        next_category = "repository"
        while not self._stop.is_set():
            now = loop.time()
            if now >= next_discovery:
                await self._discover()
                next_discovery = loop.time() + discovery_interval

            now = loop.time()
            recent_posts = [(when, kind) for when, kind in recent_posts if now - when < 3600]
            if now >= next_post:
                counts = {kind: sum(1 for _, posted_kind in recent_posts if posted_kind == kind)
                          for kind in ("repository", "news")}
                available = [kind for kind in (next_category, "news" if next_category == "repository" else "repository")
                             if counts[kind] < MAX_POSTS_PER_CATEGORY_PER_HOUR]
                published_kind = None
                for kind in available:
                    published_kind = await self._publish_next(kind)
                    if published_kind:
                        break
                if published_kind:
                    recent_posts.append((loop.time(), published_kind))
                    next_category = "news" if published_kind == "repository" else "repository"
                    pause_minutes = random.uniform(
                        self.settings.post_pause_min_minutes,
                        self.settings.post_pause_max_minutes,
                    )
                    next_post = loop.time() + pause_minutes * 60
                    log.info("Published %s; next post scheduled in %.1f minutes (last hour: %d repositories, %d news)",
                             published_kind, pause_minutes,
                             sum(1 for _, kind in recent_posts if kind == "repository"),
                             sum(1 for _, kind in recent_posts if kind == "news"))
                else:
                    if available:
                        # Retry after the next feed/repository scan rather than polling
                        # empty queues continuously.
                        next_post = max(loop.time() + 60, next_discovery)
                    else:
                        # The queue may still have items; retry as soon as a quota slot opens.
                        next_post = min(
                            when + 3600 for when, kind in recent_posts
                            if counts[kind] >= MAX_POSTS_PER_CATEGORY_PER_HOUR
                        )
                        log.info("Hourly post limit reached; next attempt in %.1f minutes",
                                 (next_post - loop.time()) / 60)

            now = loop.time()
            recent_posts = [(when, kind) for when, kind in recent_posts if now - when < 3600]
            counts = {kind: sum(1 for _, posted_kind in recent_posts if posted_kind == kind)
                      for kind in ("repository", "news")}
            quota_expiries = [when + 3600 for when, kind in recent_posts
                              if counts[kind] >= MAX_POSTS_PER_CATEGORY_PER_HOUR]
            quota_wait = min(quota_expiries) if quota_expiries else float("inf")
            timeout = max(0.0, min(next_discovery, next_post, quota_wait) - loop.time())
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass

    def stop(self):
        self._stop.set()
