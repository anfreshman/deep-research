"""Main entry point for Daily Tech Briefing.

Supports:
- Manual one-shot run: python -m daily_briefing
- Scheduled run: python -m daily_briefing --schedule "08:00"
- Source filter: python -m daily_briefing --source hackernews
- Custom page: python -m daily_briefing --page "https://example.com/articles"
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

from .analyzer import AnalysisResult, analyze_batch
from .config import BRIEFING_CONFIG
from .crawlers import (
    ArxivCrawler,
    CustomPageCrawler,
    GitHubTrendingCrawler,
    HackerNewsCrawler,
    PostItem,
)
from .filter import FilterResult, apply_threshold, filter_posts
from .reporter import ReportGenerator
from .store import BriefingStore

logger = logging.getLogger("daily_briefing")


def setup_logging(level: str = "INFO"):
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


async def run_briefing(
    sources: list[str] | None = None,
    max_posts: int | None = None,
    dry_run: bool = False,
):
    """Execute a full briefing run.

    Args:
        sources: List of source names to crawl. None means all enabled.
        max_posts: Override max posts per run.
        dry_run: If True, only crawl and filter without deep analysis.
    """
    config = BRIEFING_CONFIG
    enabled_sources = sources or [
        name for name, cfg in config["sources"].items() if cfg.get("enabled", True)
    ]

    logger.info(f"Starting daily briefing run. Sources: {enabled_sources}")

    # Initialize store
    store = BriefingStore()
    await store.initialize()

    try:
        # Phase 1: Crawl
        all_posts = await _crawl_sources(enabled_sources, config)
        logger.info(f"Phase 1 complete: {len(all_posts)} posts crawled")

        if not all_posts:
            logger.warning("No posts found. Exiting.")
            return

        # Deduplicate against already processed
        new_posts: list[PostItem] = []
        for post in all_posts:
            if not await store.is_processed(post.url):
                new_posts.append(post)
        logger.info(f"After dedup: {len(new_posts)} new posts (skipped {len(all_posts) - len(new_posts)} already processed)")

        if not new_posts:
            logger.info("All posts already processed. Nothing to do.")
            return

        # Phase 2: Filter
        filter_results = await filter_posts(new_posts)

        # Save all posts to store with their filter results
        for fr in filter_results:
            await store.save_post(
                url=fr.post.url,
                title=fr.post.title,
                source=fr.post.source,
                published_at=fr.post.published_at,
                summary=fr.post.summary,
                metadata=fr.post.metadata,
                domain=fr.domain,
                value_level=fr.value_level,
            )

        # Apply threshold
        threshold = config["analysis"].get("value_threshold", "medium")
        qualified = apply_threshold(filter_results, threshold)
        logger.info(f"Phase 2 complete: {len(qualified)} posts passed filter (threshold={threshold})")

        if dry_run:
            logger.info("Dry run mode - skipping deep analysis")
            _print_filter_summary(filter_results, qualified)
            return

        if not qualified:
            logger.info("No posts qualified for deep analysis.")
            return

        # Limit posts per run
        max_per_run = max_posts or config["analysis"].get("max_posts_per_run", 50)
        if len(qualified) > max_per_run:
            qualified = qualified[:max_per_run]
            logger.info(f"Limited to {max_per_run} posts for this run")

        # Phase 3: Deep analysis
        analyses = await analyze_batch(qualified)

        # Save analysis results
        for analysis in analyses:
            if not analysis.error:
                await store.save_analysis(
                    url=analysis.post.url,
                    report_markdown=analysis.full_report,
                    summary=analysis.summary,
                    key_findings=analysis.key_findings,
                    tech_tags=analysis.tech_tags,
                    value_score=analysis.value_score,
                    domain=analysis.domain,
                )
        logger.info(f"Phase 3 complete: {sum(1 for a in analyses if not a.error)} analyses saved")

        # Phase 4: Generate report
        successful_analyses = [a for a in analyses if not a.error]
        if successful_analyses:
            stats = await store.get_stats()
            reporter = ReportGenerator()
            report_path = await reporter.generate_daily_report(
                successful_analyses, stats=stats
            )
            logger.info(f"Phase 4 complete: Daily report at {report_path}")
        else:
            logger.warning("No successful analyses to report on.")

    finally:
        await store.close()

    logger.info("Daily briefing run complete!")


async def run_page_analysis(
    page_url: str,
    max_posts: int | None = None,
    dry_run: bool = False,
    same_domain_only: bool = True,
    link_selector: str | None = None,
):
    """Analyze all articles/posts from a given list page URL.

    This crawls the given page, extracts all article links,
    filters them, and runs deep analysis on each.

    Args:
        page_url: The URL of the page containing article/post links.
        max_posts: Max number of posts to analyze.
        dry_run: If True, only crawl and filter without analysis.
        same_domain_only: Only follow links on the same domain.
        link_selector: CSS selector to target specific links (e.g., "h2 a").
    """
    config = BRIEFING_CONFIG

    logger.info(f"Starting page analysis for: {page_url}")

    # Initialize store
    store = BriefingStore()
    await store.initialize()

    try:
        # Phase 1: Crawl the given page
        crawler = CustomPageCrawler(
            page_url=page_url,
            max_items=max_posts or config["analysis"].get("max_posts_per_run", 50),
            same_domain_only=same_domain_only,
            link_selector=link_selector,
        )
        all_posts = await crawler.fetch_latest()
        logger.info(f"Phase 1 complete: extracted {len(all_posts)} links from page")

        if not all_posts:
            logger.warning("No article links found on the page. Try --selector to target specific links.")
            return

        # Deduplicate
        new_posts: list[PostItem] = []
        for post in all_posts:
            if not await store.is_processed(post.url):
                new_posts.append(post)
        logger.info(f"After dedup: {len(new_posts)} new posts")

        if not new_posts:
            logger.info("All posts already processed.")
            return

        # Phase 2: Filter
        filter_results = await filter_posts(new_posts)

        for fr in filter_results:
            await store.save_post(
                url=fr.post.url,
                title=fr.post.title,
                source=fr.post.source,
                published_at=fr.post.published_at,
                summary=fr.post.summary,
                metadata=fr.post.metadata,
                domain=fr.domain,
                value_level=fr.value_level,
            )

        threshold = config["analysis"].get("value_threshold", "medium")
        qualified = apply_threshold(filter_results, threshold)
        logger.info(f"Phase 2 complete: {len(qualified)} posts passed filter")

        if dry_run:
            _print_filter_summary(filter_results, qualified)
            return

        if not qualified:
            logger.info("No posts qualified for deep analysis.")
            return

        # Phase 3: Deep analysis
        analyses = await analyze_batch(qualified)

        for analysis in analyses:
            if not analysis.error:
                await store.save_analysis(
                    url=analysis.post.url,
                    report_markdown=analysis.full_report,
                    summary=analysis.summary,
                    key_findings=analysis.key_findings,
                    tech_tags=analysis.tech_tags,
                    value_score=analysis.value_score,
                    domain=analysis.domain,
                )
        logger.info(f"Phase 3 complete: {sum(1 for a in analyses if not a.error)} analyses saved")

        # Phase 4: Generate report
        successful_analyses = [a for a in analyses if not a.error]
        if successful_analyses:
            stats = await store.get_stats()
            reporter = ReportGenerator()
            report_path = await reporter.generate_daily_report(
                successful_analyses, stats=stats
            )
            logger.info(f"Phase 4 complete: Report at {report_path}")
        else:
            logger.warning("No successful analyses to report on.")

    finally:
        await store.close()

    logger.info("Page analysis complete!")


async def _crawl_sources(sources: list[str], config: dict) -> list[PostItem]:
    """Crawl all enabled sources and return combined posts."""
    all_posts: list[PostItem] = []
    since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    crawlers = {
        "hackernews": lambda: HackerNewsCrawler(
            min_score=config["sources"]["hackernews"].get("min_score", 10),
            max_items=config["sources"]["hackernews"].get("max_items", 30),
        ),
        "arxiv": lambda: ArxivCrawler(
            categories=config["sources"]["arxiv"].get("categories"),
            max_results=config["sources"]["arxiv"].get("max_results", 20),
        ),
        "github_trending": lambda: GitHubTrendingCrawler(
            languages=config["sources"]["github_trending"].get("languages"),
            max_items=config["sources"]["github_trending"].get("max_items", 20),
        ),
    }

    for source_name in sources:
        if source_name not in crawlers:
            logger.warning(f"Unknown source: {source_name}")
            continue

        try:
            crawler = crawlers[source_name]()
            posts = await crawler.fetch_latest(since=since)
            all_posts.extend(posts)
            logger.info(f"Crawled {source_name}: {len(posts)} posts")
        except Exception as e:
            logger.error(f"Failed to crawl {source_name}: {e}")

    return all_posts


def _print_filter_summary(all_results: list[FilterResult], qualified: list[FilterResult]):
    """Print a summary of filter results for dry run."""
    print("\n" + "=" * 60)
    print("FILTER SUMMARY (DRY RUN)")
    print("=" * 60)
    print(f"Total posts: {len(all_results)}")
    print(f"Qualified for analysis: {len(qualified)}")
    print()

    for level in ("high", "medium", "low"):
        items = [r for r in all_results if r.value_level == level]
        if items:
            print(f"\n--- {level.upper()} ({len(items)}) ---")
            for r in items[:10]:
                print(f"  [{r.post.source}] {r.post.title}")
                print(f"    Domain: {r.domain} | Reason: {r.reason}")


def cli():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Daily Tech Briefing - 每日技术洞察工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m daily_briefing                        # Run once (all sources)
  python -m daily_briefing --schedule 08:00       # Run daily at 08:00
  python -m daily_briefing --source hackernews    # Only crawl HN
  python -m daily_briefing --dry-run              # Crawl + filter only
  python -m daily_briefing --page "https://news.ycombinator.com"  # Analyze a page
  python -m daily_briefing --page "https://blog.example.com" --selector "article h2 a"
        """,
    )
    parser.add_argument(
        "--page",
        type=str,
        default=None,
        help="Analyze all article links from this page URL",
    )
    parser.add_argument(
        "--selector",
        type=str,
        default=None,
        help="CSS selector to target specific links on the page (use with --page)",
    )
    parser.add_argument(
        "--all-domains",
        action="store_true",
        help="Follow links to external domains too (use with --page, default: same domain only)",
    )
    parser.add_argument(
        "--schedule",
        type=str,
        default=None,
        help="Schedule daily run at HH:MM (e.g., '08:00')",
    )
    parser.add_argument(
        "--source",
        type=str,
        nargs="+",
        choices=["hackernews", "arxiv", "github_trending"],
        default=None,
        help="Only crawl specific sources",
    )
    parser.add_argument(
        "--max-posts",
        type=int,
        default=None,
        help="Max posts to analyze per run",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only crawl and filter, skip deep analysis",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)

    if args.page:
        asyncio.run(run_page_analysis(
            page_url=args.page,
            max_posts=args.max_posts,
            dry_run=args.dry_run,
            same_domain_only=not args.all_domains,
            link_selector=args.selector,
        ))
    elif args.schedule:
        _run_scheduled(args.schedule, args.source, args.max_posts, args.dry_run)
    else:
        asyncio.run(run_briefing(
            sources=args.source,
            max_posts=args.max_posts,
            dry_run=args.dry_run,
        ))


def _run_scheduled(
    schedule_time: str,
    sources: list[str] | None,
    max_posts: int | None,
    dry_run: bool,
):
    """Run the briefing on a daily schedule."""
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.error("apscheduler is required for scheduled mode: pip install apscheduler")
        sys.exit(1)

    hour, minute = schedule_time.split(":")
    scheduler = BlockingScheduler()

    def job():
        logger.info(f"Scheduled run triggered at {datetime.now()}")
        asyncio.run(run_briefing(sources=sources, max_posts=max_posts, dry_run=dry_run))

    scheduler.add_job(
        job,
        CronTrigger(hour=int(hour), minute=int(minute)),
        id="daily_briefing",
        name="Daily Tech Briefing",
    )

    logger.info(f"Scheduler started. Next run at {schedule_time} daily. Press Ctrl+C to exit.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")


if __name__ == "__main__":
    cli()
