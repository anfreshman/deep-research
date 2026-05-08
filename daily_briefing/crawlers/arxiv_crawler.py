"""arXiv crawler using the arxiv Python package."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import arxiv

from .base import BaseCrawler, PostItem

logger = logging.getLogger(__name__)


class ArxivCrawler(BaseCrawler):
    """Fetches recent papers from arXiv by category."""

    source_name = "arxiv"

    def __init__(
        self,
        categories: list[str] | None = None,
        max_results: int = 20,
    ):
        self.categories = categories or ["cs.AI", "cs.LG", "cs.CL", "q-fin.CP", "cs.SE"]
        self.max_results = max_results

    async def fetch_latest(self, since: datetime | None = None) -> list[PostItem]:
        if since is None:
            since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

        cat_query = " OR ".join(f"cat:{cat}" for cat in self.categories)
        search = arxiv.Search(
            query=cat_query,
            max_results=self.max_results,
            sort_by=arxiv.SortCriterion.SubmittedDate,
            sort_order=arxiv.SortOrder.Descending,
        )

        posts: list[PostItem] = []
        client = arxiv.Client()
        for result in client.results(search):
            published = result.published.replace(tzinfo=timezone.utc)
            if published < since:
                continue

            posts.append(PostItem(
                url=result.entry_id,
                title=result.title.strip().replace("\n", " "),
                source=self.source_name,
                published_at=published,
                summary=result.summary.strip().replace("\n", " ")[:500],
                metadata={
                    "authors": [a.name for a in result.authors[:5]],
                    "categories": result.categories,
                    "pdf_url": result.pdf_url,
                    "primary_category": result.primary_category,
                },
            ))

        logger.info(f"arXiv: fetched {len(posts)} papers (categories={self.categories})")
        return posts
