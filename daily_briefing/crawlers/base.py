"""Base crawler interface and data models."""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class PostItem:
    """Represents a single post/article fetched from a source."""

    url: str
    title: str
    source: str  # "hackernews" / "arxiv" / "github_trending"
    published_at: datetime
    summary: str = ""
    metadata: dict = field(default_factory=dict)

    def __hash__(self):
        return hash(self.url)

    def __eq__(self, other):
        if isinstance(other, PostItem):
            return self.url == other.url
        return False


class BaseCrawler(abc.ABC):
    """Abstract base class for all crawlers."""

    source_name: str = "unknown"

    @abc.abstractmethod
    async def fetch_latest(self, since: datetime | None = None) -> list[PostItem]:
        """Fetch latest posts since the given datetime.

        Args:
            since: Only fetch posts published after this time.
                   If None, fetch today's posts.

        Returns:
            List of PostItem objects.
        """
        ...
