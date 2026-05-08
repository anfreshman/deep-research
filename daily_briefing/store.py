"""SQLite storage layer for incremental tracking and analysis persistence."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

import aiosqlite

from .config import BRIEFING_CONFIG

logger = logging.getLogger(__name__)

DB_PATH = BRIEFING_CONFIG["db_path"]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS posts (
    url TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    published_at TEXT NOT NULL,
    domain TEXT DEFAULT '',
    value_level TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    metadata_json TEXT DEFAULT '{}',
    fetched_at TEXT NOT NULL,
    processed_at TEXT
);

CREATE TABLE IF NOT EXISTS analyses (
    url TEXT PRIMARY KEY,
    report_markdown TEXT NOT NULL,
    summary TEXT DEFAULT '',
    key_findings_json TEXT DEFAULT '[]',
    tech_tags_json TEXT DEFAULT '[]',
    value_score REAL DEFAULT 0,
    domain TEXT DEFAULT '',
    analyzed_at TEXT NOT NULL,
    FOREIGN KEY (url) REFERENCES posts(url)
);

CREATE INDEX IF NOT EXISTS idx_posts_source ON posts(source);
CREATE INDEX IF NOT EXISTS idx_posts_published ON posts(published_at);
CREATE INDEX IF NOT EXISTS idx_posts_value ON posts(value_level);
CREATE INDEX IF NOT EXISTS idx_analyses_score ON analyses(value_score);
"""


class BriefingStore:
    """Async SQLite store for post tracking and analysis results."""

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or DB_PATH
        self._db: aiosqlite.Connection | None = None

    async def initialize(self):
        """Create database and tables if they don't exist."""
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._db = await aiosqlite.connect(self.db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA_SQL)
        await self._db.commit()
        logger.info(f"Database initialized at {self.db_path}")

    async def close(self):
        if self._db:
            await self._db.close()
            self._db = None

    async def is_processed(self, url: str) -> bool:
        """Check if a URL has already been processed."""
        async with self._db.execute(
            "SELECT 1 FROM posts WHERE url = ? AND processed_at IS NOT NULL", (url,)
        ) as cursor:
            return await cursor.fetchone() is not None

    async def get_unprocessed_urls(self) -> list[str]:
        """Get URLs that have been fetched but not yet analyzed."""
        async with self._db.execute(
            "SELECT url FROM posts WHERE processed_at IS NULL"
        ) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]

    async def save_post(
        self,
        url: str,
        title: str,
        source: str,
        published_at: datetime,
        summary: str = "",
        metadata: dict | None = None,
        domain: str = "",
        value_level: str = "",
    ):
        """Save a fetched post (upsert)."""
        now = datetime.now(timezone.utc).isoformat()
        metadata_json = json.dumps(metadata or {}, ensure_ascii=False)
        await self._db.execute(
            """INSERT INTO posts (url, title, source, published_at, summary, metadata_json, domain, value_level, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                title = excluded.title,
                domain = excluded.domain,
                value_level = excluded.value_level""",
            (url, title, source, published_at.isoformat(), summary, metadata_json, domain, value_level, now),
        )
        await self._db.commit()

    async def mark_processed(self, url: str):
        """Mark a post as processed (analysis complete)."""
        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            "UPDATE posts SET processed_at = ? WHERE url = ?", (now, url)
        )
        await self._db.commit()

    async def save_analysis(
        self,
        url: str,
        report_markdown: str,
        summary: str = "",
        key_findings: list[str] | None = None,
        tech_tags: list[str] | None = None,
        value_score: float = 0,
        domain: str = "",
    ):
        """Save analysis results for a post."""
        now = datetime.now(timezone.utc).isoformat()
        await self._db.execute(
            """INSERT INTO analyses (url, report_markdown, summary, key_findings_json, tech_tags_json, value_score, domain, analyzed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                report_markdown = excluded.report_markdown,
                summary = excluded.summary,
                key_findings_json = excluded.key_findings_json,
                tech_tags_json = excluded.tech_tags_json,
                value_score = excluded.value_score,
                domain = excluded.domain,
                analyzed_at = excluded.analyzed_at""",
            (
                url,
                report_markdown,
                summary,
                json.dumps(key_findings or [], ensure_ascii=False),
                json.dumps(tech_tags or [], ensure_ascii=False),
                value_score,
                domain,
                now,
            ),
        )
        await self._db.commit()
        await self.mark_processed(url)

    async def get_today_analyses(self, date: str | None = None) -> list[dict]:
        """Get all analyses for a given date (default today)."""
        if date is None:
            date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        async with self._db.execute(
            """SELECT a.url, a.report_markdown, a.summary, a.key_findings_json,
                      a.tech_tags_json, a.value_score, a.domain, a.analyzed_at,
                      p.title, p.source, p.published_at, p.metadata_json
            FROM analyses a
            JOIN posts p ON a.url = p.url
            WHERE a.analyzed_at LIKE ?
            ORDER BY a.value_score DESC""",
            (f"{date}%",),
        ) as cursor:
            rows = await cursor.fetchall()
            results = []
            for row in rows:
                results.append({
                    "url": row[0],
                    "report_markdown": row[1],
                    "summary": row[2],
                    "key_findings": json.loads(row[3]),
                    "tech_tags": json.loads(row[4]),
                    "value_score": row[5],
                    "domain": row[6],
                    "analyzed_at": row[7],
                    "title": row[8],
                    "source": row[9],
                    "published_at": row[10],
                    "metadata": json.loads(row[11]),
                })
            return results

    async def get_stats(self, date: str | None = None) -> dict:
        """Get statistics for a given date."""
        if date is None:
            date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        async with self._db.execute(
            "SELECT COUNT(*) FROM posts WHERE fetched_at LIKE ?", (f"{date}%",)
        ) as cursor:
            total_posts = (await cursor.fetchone())[0]

        async with self._db.execute(
            "SELECT COUNT(*) FROM posts WHERE fetched_at LIKE ? AND value_level IN ('high', 'medium')",
            (f"{date}%",),
        ) as cursor:
            filtered_count = (await cursor.fetchone())[0]

        async with self._db.execute(
            "SELECT COUNT(*) FROM analyses WHERE analyzed_at LIKE ?", (f"{date}%",)
        ) as cursor:
            analyzed_count = (await cursor.fetchone())[0]

        return {
            "total_posts": total_posts,
            "filtered_count": filtered_count,
            "analyzed_count": analyzed_count,
        }
