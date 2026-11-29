"""Fetch and persist recent items from configured RSS and Atom feeds."""
import asyncio
import html
import json
import logging
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urldefrag
import xml.etree.ElementTree as ET

import aiohttp

log = logging.getLogger(__name__)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


def _text(value: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(value)
        return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    except (ValueError, AssertionError):
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", value)).strip()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, names: set[str]) -> str:
    for child in element.iter():
        if child is not element and _local_name(child.tag) in names:
            value = " ".join(child.itertext()).strip()
            if value:
                return value
    return ""


def _link(element: ET.Element) -> str:
    for child in element:
        if _local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href", "").strip()
        if href:
            rel = child.attrib.get("rel", "alternate")
            if rel == "alternate":
                return href
        value = (child.text or "").strip()
        if value:
            return value
    return ""


def _image_url(element: ET.Element) -> str | None:
    for child in element.iter():
        if _local_name(child.tag) not in {"content", "thumbnail", "enclosure"}:
            continue
        url = child.attrib.get("url") or child.attrib.get("href")
        mime = child.attrib.get("type", "")
        if url and (not mime or mime.startswith("image/")) and url.startswith(("https://", "http://")):
            return url
    # Some RSS descriptions include a literal <img src="..."> fragment.
    markup = html.unescape(ET.tostring(element, encoding="unicode"))
    match = re.search(r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", markup, re.I)
    if match and match.group(1).startswith(("https://", "http://")):
        return match.group(1)
    return None


class RSSParser:
    def __init__(self, config_path: Path, max_items_per_feed: int = 1):
        self.config_path = config_path
        self.max_items_per_feed = max_items_per_feed
        self.timeout = aiohttp.ClientTimeout(total=30)

    def _feeds(self) -> list[dict[str, str]]:
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            feeds = data.get("feeds", [])
            if not isinstance(feeds, list):
                raise ValueError("feeds must be a list")
            return [feed for feed in feeds if isinstance(feed, dict) and feed.get("name") and feed.get("url")]
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            log.error("Cannot read RSS sources file %s: %s", self.config_path, exc)
            return []

    async def fetch_new(self, db) -> int:
        added = 0
        async with aiohttp.ClientSession(
            timeout=self.timeout,
            headers={"User-Agent": "GitHubRadar/1.0 (RSS reader; contact: admin)"},
        ) as session:
            for feed in self._feeds():
                try:
                    async with session.get(feed["url"]) as response:
                        response.raise_for_status()
                        body = await response.read()
                    root = ET.fromstring(body)
                    items = [node for node in root.iter() if _local_name(node.tag) in {"item", "entry"}]
                    count = 0
                    for item in items:
                        title = _text(_child_text(item, {"title"}))
                        link = _link(item)
                        if not title or not link:
                            continue
                        summary = _text(_child_text(item, {"description", "summary", "content", "encoded"}))
                        published = _child_text(item, {"pubdate", "published", "updated", "date"})
                        article = {
                            "url": urldefrag(link)[0], "title": title[:500],
                            "summary": summary[:5000], "source": feed["name"],
                            "published_at": published[:100], "image_url": _image_url(item),
                        }
                        if db.add_rss_article(article):
                            added += 1
                            count += 1
                        if count >= self.max_items_per_feed:
                            break
                    log.info("RSS feed %s: saved %d new articles", feed["name"], count)
                except (aiohttp.ClientError, asyncio.TimeoutError, ET.ParseError, OSError, ValueError) as exc:
                    log.warning("Could not read RSS feed %s: %s", feed.get("name", feed["url"]), exc)
                except Exception:
                    log.exception("Unexpected error processing RSS feed %s", feed.get("name", feed["url"]))
        log.info("RSS polling saved %d new articles", added)
        return added
