"""Custom page crawler - extracts article links from any given URL."""

from __future__ import annotations

import logging
import ssl
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import aiohttp
import certifi
from bs4 import BeautifulSoup

from .base import BaseCrawler, PostItem

logger = logging.getLogger(__name__)


def _create_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


SKIP_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".css", ".js",
    ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3", ".pdf", ".zip",
}

SKIP_PATHS = {
    "/login", "/signup", "/register", "/auth", "/account", "/settings",
    "/privacy", "/terms", "/about", "/contact", "/help", "/faq",
}


class CustomPageCrawler(BaseCrawler):
    """Extracts article/post links from any given page URL.

    Fetches the page, parses all hyperlinks, filters out navigation/static
    links, and returns potential article URLs as PostItems.
    """

    source_name = "custom_page"

    def __init__(
        self,
        page_url: str,
        max_items: int = 50,
        same_domain_only: bool = True,
        link_selector: str | None = None,
    ):
        """
        Args:
            page_url: The list page URL to crawl.
            max_items: Maximum links to extract.
            same_domain_only: Only keep links from the same domain.
            link_selector: Optional CSS selector to narrow link extraction
                           (e.g., "article a", ".post-title a", "h2 a").
        """
        self.page_url = page_url
        self.max_items = max_items
        self.same_domain_only = same_domain_only
        self.link_selector = link_selector
        self._base_domain = urlparse(page_url).netloc

    async def fetch_latest(self, since: datetime | None = None) -> list[PostItem]:
        connector = aiohttp.TCPConnector(ssl=_create_ssl_context())
        async with aiohttp.ClientSession(connector=connector) as session:
            html = await self._fetch_page(session, self.page_url)
            if not html:
                return []

            links = self._extract_links(html)
            logger.info(f"CustomPage: extracted {len(links)} candidate links from {self.page_url}")

            posts = [
                PostItem(
                    url=url,
                    title=title or url,
                    source=self.source_name,
                    published_at=datetime.now(timezone.utc),
                    summary="",
                    metadata={"parent_page": self.page_url},
                )
                for title, url in links[: self.max_items]
            ]

            return posts

    async def _fetch_page(self, session: aiohttp.ClientSession, url: str) -> str | None:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; DailyBriefingBot/1.0)"}
        try:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    logger.warning(f"CustomPage: got status {resp.status} for {url}")
                    return None
                return await resp.text()
        except Exception as e:
            logger.error(f"CustomPage: failed to fetch {url}: {e}")
            return None

    def _extract_links(self, html: str) -> list[tuple[str, str]]:
        """Extract and filter article links from HTML.

        Returns:
            List of (title, url) tuples.
        """
        soup = BeautifulSoup(html, "html.parser")

        if self.link_selector:
            anchors = soup.select(self.link_selector)
        else:
            anchors = soup.find_all("a", href=True)

        seen_urls: set[str] = set()
        results: list[tuple[str, str]] = []

        for a in anchors:
            href = a.get("href", "").strip()
            if not href or href.startswith("#") or href.startswith("javascript:"):
                continue

            url = urljoin(self.page_url, href)
            parsed = urlparse(url)

            if not parsed.scheme.startswith("http"):
                continue

            if self.same_domain_only and parsed.netloc != self._base_domain:
                continue

            if any(parsed.path.lower().endswith(ext) for ext in SKIP_EXTENSIONS):
                continue

            if any(parsed.path.lower().startswith(skip) for skip in SKIP_PATHS):
                continue

            # Skip very short paths (likely navigation, e.g., "/", "/news")
            path_parts = [p for p in parsed.path.split("/") if p]
            if len(path_parts) < 1:
                continue

            if url in seen_urls:
                continue
            seen_urls.add(url)

            title = a.get_text(strip=True)
            # Skip links with no meaningful text
            if len(title) < 5:
                continue

            results.append((title, url))

        return results
