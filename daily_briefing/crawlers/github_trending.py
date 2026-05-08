"""GitHub Trending crawler by scraping the trending page."""

from __future__ import annotations

import logging
import ssl
from datetime import datetime, timezone

import aiohttp
import certifi
from bs4 import BeautifulSoup

from .base import BaseCrawler, PostItem

logger = logging.getLogger(__name__)

GITHUB_TRENDING_URL = "https://github.com/trending"


def _create_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


class GitHubTrendingCrawler(BaseCrawler):
    """Fetches trending repositories from GitHub."""

    source_name = "github_trending"

    def __init__(
        self,
        languages: list[str] | None = None,
        max_items: int = 20,
    ):
        self.languages = languages or ["python", "typescript", "rust", "go"]
        self.max_items = max_items

    async def fetch_latest(self, since: datetime | None = None) -> list[PostItem]:
        posts: list[PostItem] = []

        connector = aiohttp.TCPConnector(ssl=_create_ssl_context())
        async with aiohttp.ClientSession(connector=connector) as session:
            for language in self.languages:
                url = f"{GITHUB_TRENDING_URL}/{language}?since=daily"
                items = await self._fetch_trending_page(session, url, language)
                posts.extend(items)
                if len(posts) >= self.max_items:
                    break

        posts = posts[: self.max_items]
        logger.info(f"GitHub Trending: fetched {len(posts)} repos")
        return posts

    async def _fetch_trending_page(
        self, session: aiohttp.ClientSession, url: str, language: str
    ) -> list[PostItem]:
        items: list[PostItem] = []
        try:
            headers = {"User-Agent": "Mozilla/5.0 (compatible; DailyBriefingBot/1.0)"}
            async with session.get(url, headers=headers) as resp:
                if resp.status != 200:
                    logger.warning(f"GitHub trending returned {resp.status} for {language}")
                    return []
                html = await resp.text()
        except Exception as e:
            logger.error(f"Failed to fetch GitHub trending for {language}: {e}")
            return []

        soup = BeautifulSoup(html, "html.parser")
        articles = soup.select("article.Box-row")

        for article in articles:
            h2 = article.select_one("h2")
            if not h2:
                continue
            a_tag = h2.select_one("a")
            if not a_tag:
                continue

            repo_path = a_tag.get("href", "").strip("/")
            if not repo_path:
                continue

            repo_url = f"https://github.com/{repo_path}"
            repo_name = repo_path.replace("/", " / ")

            description_p = article.select_one("p")
            description = description_p.get_text(strip=True) if description_p else ""

            stars_today = ""
            star_span = article.select_one("span.d-inline-block.float-sm-right")
            if star_span:
                stars_today = star_span.get_text(strip=True)

            total_stars = ""
            star_links = article.select("a.Link--muted")
            if star_links:
                total_stars = star_links[0].get_text(strip=True)

            items.append(PostItem(
                url=repo_url,
                title=repo_name,
                source=self.source_name,
                published_at=datetime.now(timezone.utc),
                summary=description,
                metadata={
                    "language": language,
                    "stars_today": stars_today,
                    "total_stars": total_stars,
                    "repo_path": repo_path,
                },
            ))

        return items
