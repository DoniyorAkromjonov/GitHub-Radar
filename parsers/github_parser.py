"""GitHub Search API discovery and repository metadata retrieval."""
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import aiohttp

log = logging.getLogger(__name__)
QUERIES = [
    "AI tools language:Python", "machine learning tools", "developer tools", "self hosted applications",
    "automation tools", "interesting libraries language:Python", "creative coding", "open source productivity",
    "web development tools", "cybersecurity tools",
]


class GitHubParser:
    def __init__(self, token: str):
        self.headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        self.timeout = aiohttp.ClientTimeout(total=25)

    async def _get(self, session: aiohttp.ClientSession, url: str, params: dict | None = None):
        async with session.get(url, params=params, headers=self.headers) as response:
            if response.status == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
                log.warning("GitHub API rate limit reached; reset at %s", response.headers.get("X-RateLimit-Reset"))
                return None
            if response.status == 404:
                return None
            response.raise_for_status()
            return await response.json()

    async def search(self, limit: int = 30, min_stars: int = 0) -> list[dict]:
        log.info("Starting GitHub repository search")
        since = (datetime.now(timezone.utc) - timedelta(days=180)).date().isoformat()
        gathered: dict[str, dict] = {}
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            for query in QUERIES:
                try:
                    data = await self._get(session, "https://api.github.com/search/repositories", {
                        "q": f"{query} pushed:>{since} fork:false stars:>={min_stars}",
                        "sort": "updated", "order": "desc", "per_page": min(limit, 10),
                    })
                    for item in (data or {}).get("items", []):
                        gathered[item["html_url"].rstrip("/")] = self._normalize(item)
                    await asyncio.sleep(0.7)
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    log.warning("GitHub search failed for %r: %s", query, exc)
        repos = list(gathered.values())
        # Mix recent smaller projects with established projects; rank selection is left to AI.
        repos.sort(key=lambda r: (r["updated_at"], min(r["stars"], 5000)), reverse=True)
        repos = repos[:limit]
        # Search results do not include README text; retrieve it separately so AI can
        # ground its assessment in the project's own documentation.
        semaphore = asyncio.Semaphore(5)
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async def enrich(repo: dict) -> None:
                async with semaphore:
                    try:
                        owner, name = repo["name"].split("/", 1)
                        readme = await self._get(session, f"https://api.github.com/repos/{owner}/{name}/readme")
                        if readme and readme.get("content"):
                            import base64
                            repo["readme"] = base64.b64decode(readme["content"]).decode("utf-8", errors="replace")[:12000]
                    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                        log.debug("README unavailable for %s: %s", repo["name"], exc)
            await asyncio.gather(*(enrich(repo) for repo in repos))
        log.info("GitHub search found %d unique repositories", len(repos))
        return repos

    @staticmethod
    def _normalize(item: dict) -> dict:
        return {"url": item["html_url"].rstrip("/"), "name": item["full_name"], "owner": item["owner"]["login"],
                "owner_avatar_url": item.get("owner", {}).get("avatar_url"),
                "description": item.get("description") or "", "stars": item.get("stargazers_count", 0),
                "forks": item.get("forks_count", 0), "open_issues_count": item.get("open_issues_count"),
                "language": item.get("language") or "",
                "created_at": item.get("created_at", ""), "updated_at": item.get("updated_at", ""),
                "topics": item.get("topics", []), "readme": ""}

    async def latest_release_date(self, url_or_name: str) -> str | None:
        """Return the latest published release date when the repository has one."""
        parsed = urlparse(url_or_name)
        path = parsed.path.strip("/") if parsed.netloc else url_or_name.strip("/")
        bits = path.split("/")
        if len(bits) < 2 or not re.fullmatch(r"[A-Za-z0-9_.-]+", bits[0]) or not re.fullmatch(r"[A-Za-z0-9_.-]+", bits[1]):
            return None
        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                release = await self._get(session, f"https://api.github.com/repos/{bits[0]}/{bits[1]}/releases/latest")
                return release.get("published_at") if release else None
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            log.warning("Could not retrieve latest release date for %s: %s", url_or_name, exc)
            return None

    async def get_repository(self, url_or_name: str) -> dict | None:
        parsed = urlparse(url_or_name)
        path = parsed.path.strip("/") if parsed.netloc else url_or_name.strip("/")
        bits = path.split("/")
        if len(bits) < 2 or not re.fullmatch(r"[A-Za-z0-9_.-]+", bits[0]) or not re.fullmatch(r"[A-Za-z0-9_.-]+", bits[1]):
            return None
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            try:
                item = await self._get(session, f"https://api.github.com/repos/{bits[0]}/{bits[1]}")
                if not item:
                    return None
                repo = self._normalize(item)
                readme = await self._get(session, f"https://api.github.com/repos/{bits[0]}/{bits[1]}/readme")
                if readme and readme.get("content"):
                    import base64
                    repo["readme"] = base64.b64decode(readme["content"]).decode("utf-8", errors="replace")[:12000]
                return repo
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
                log.warning("Could not retrieve repository %s: %s", url_or_name, exc)
                return None
