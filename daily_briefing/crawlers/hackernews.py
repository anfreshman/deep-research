"""Hacker News crawler using the official Firebase API."""

from __future__ import annotations

import asyncio
import logging
import ssl
from datetime import datetime, timezone

import aiohttp
import certifi

from .base import BaseCrawler, PostItem

logger = logging.getLogger(__name__)

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"


def _create_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


class HackerNewsCrawler(BaseCrawler):
    """Fetches top stories from Hacker News."""

    source_name = "hackernews"

    def __init__(self, min_score: int = 10, max_items: int = 30):
        self.min_score = min_score
        self.max_items = max_items

    async def fetch_latest(self, since: datetime | None = None) -> list[PostItem]:
        if since is None:
            since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

        posts: list[PostItem] = []
        connector = aiohttp.TCPConnector(ssl=_create_ssl_context())
        async with aiohttp.ClientSession(connector=connector) as session:
            story_ids = await self._get_top_stories(session)
            tasks = [
                self._fetch_item(session, story_id)
                for story_id in story_ids[: self.max_items * 2]
            ]
            items = await asyncio.gather(*tasks, return_exceptions=True)

            for item in items:
                if isinstance(item, Exception):
                    continue
                if item is None:
                    continue
                if item.get("score", 0) < self.min_score:
                    continue
                item_time = datetime.fromtimestamp(item.get("time", 0), tz=timezone.utc)
                if item_time < since:
                    continue
                if item.get("type") != "story" or not item.get("url"):
                    continue

                posts.append(PostItem(
                    url=item["url"],
                    title=item.get("title", ""),
                    source=self.source_name,
                    published_at=item_time,
                    summary=item.get("title", ""),
                    metadata={
                        "score": item.get("score", 0),
                        "comments": item.get("descendants", 0),
                        "hn_id": item.get("id"),
                        "hn_url": f"https://news.ycombinator.com/item?id={item.get('id')}",
                    },
                ))
                if len(posts) >= self.max_items:
                    break

        logger.info(f"HackerNews: fetched {len(posts)} posts (min_score={self.min_score})")
        return posts

    async def _get_top_stories(self, session: aiohttp.ClientSession) -> list[int]:
        url = f"{HN_API_BASE}/topstories.json"
        async with session.get(url) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def _fetch_item(self, session: aiohttp.ClientSession, item_id: int) -> dict | None:
        url = f"{HN_API_BASE}/item/{item_id}.json"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                return await resp.json()
        except Exception as e:
            logger.debug(f"Failed to fetch HN item {item_id}: {e}")
            return None
