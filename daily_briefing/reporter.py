"""Daily report generator using Jinja2 templates."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from gpt_researcher.config import Config
from gpt_researcher.utils.llm import create_chat_completion

from .analyzer import AnalysisResult
from .config import BRIEFING_CONFIG

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"

TREND_SUMMARY_PROMPT = """Based on the following technology posts analyzed today, write a brief trend observation (3-5 sentences) in Chinese.
Focus on emerging patterns, notable shifts, and cross-cutting themes.

Posts analyzed:
{posts_summary}

Write the trend observation directly, no preamble:"""


class ReportGenerator:
    """Generates daily reports and individual post analysis reports."""

    def __init__(self, output_dir: str | None = None):
        self.output_dir = output_dir or BRIEFING_CONFIG["output_dir"]
        self.env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    async def generate_daily_report(
        self,
        analyses: list[AnalysisResult],
        date: str | None = None,
        stats: dict | None = None,
    ) -> str:
        """Generate the comprehensive daily report.

        Args:
            analyses: List of completed analysis results.
            date: Report date string (YYYY-MM-DD). Defaults to today.
            stats: Optional statistics dict from the store.

        Returns:
            Path to the generated daily report file.
        """
        if date is None:
            date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        date_dir = os.path.join(self.output_dir, date)
        os.makedirs(date_dir, exist_ok=True)

        # Generate individual post reports first
        for analysis in analyses:
            if analysis.full_report:
                await self._write_post_report(analysis, date_dir)

        # Separate by value
        high_value = [a for a in analyses if a.value_score >= 7]
        medium_value = [a for a in analyses if 4 <= a.value_score < 7]

        # Sort by score descending
        high_value.sort(key=lambda x: x.value_score, reverse=True)
        medium_value.sort(key=lambda x: x.value_score, reverse=True)

        # Generate trend summary
        trend_summary = await self._generate_trend_summary(analyses)

        # Collect unique domains and sources
        domains = sorted(set(a.domain for a in analyses if a.domain and a.domain != "other"))
        sources = sorted(set(a.post.source for a in analyses))

        # Build template context
        context = {
            "date": date,
            "total_posts": stats.get("total_posts", len(analyses)) if stats else len(analyses),
            "filtered_count": stats.get("filtered_count", len(analyses)) if stats else len(analyses),
            "analyzed_count": stats.get("analyzed_count", len(analyses)) if stats else len(analyses),
            "domains": domains or BRIEFING_CONFIG["domains"],
            "sources": sources,
            "high_value_items": [self._analysis_to_template_item(a, date_dir) for a in high_value],
            "medium_value_items": [self._analysis_to_template_item(a, date_dir) for a in medium_value],
            "trend_summary": trend_summary,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }

        template = self.env.get_template("daily_report.md")
        report_content = template.render(**context)

        report_path = os.path.join(date_dir, "daily_report.md")
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report_content)

        logger.info(f"Daily report generated: {report_path}")
        return report_path

    async def _write_post_report(self, analysis: AnalysisResult, date_dir: str) -> str:
        """Write individual post analysis report."""
        template = self.env.get_template("post_analysis.md")

        context = {
            "post": analysis.post,
            "domain": analysis.domain,
            "value_score": analysis.value_score,
            "summary": analysis.summary,
            "key_findings": analysis.key_findings,
            "full_report": analysis.full_report,
            "tech_tags": analysis.tech_tags,
            "analyzed_at": analysis.analyzed_at,
        }

        content = template.render(**context)

        safe_title = "".join(
            c if c.isalnum() or c in ("-", "_", " ") else ""
            for c in analysis.post.title
        )[:60].strip()
        filename = f"{safe_title}.md"
        filepath = os.path.join(date_dir, "posts", filename)
        os.makedirs(os.path.dirname(filepath), exist_ok=True)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)

        return filepath

    def _analysis_to_template_item(self, analysis: AnalysisResult, date_dir: str) -> dict:
        """Convert analysis result to template-friendly dict."""
        safe_title = "".join(
            c if c.isalnum() or c in ("-", "_", " ") else ""
            for c in analysis.post.title
        )[:60].strip()

        return {
            "title": analysis.post.title,
            "url": analysis.post.url,
            "source": analysis.post.source,
            "domain": analysis.domain,
            "value_score": analysis.value_score,
            "summary": analysis.summary,
            "tech_tags": analysis.tech_tags,
            "report_path": f"posts/{safe_title}.md",
        }

    async def _generate_trend_summary(self, analyses: list[AnalysisResult]) -> str:
        """Use LLM to generate a trend summary from all analyses."""
        if not analyses:
            return "今日暂无足够数据生成趋势观察。"

        posts_summary = "\n".join(
            f"- [{a.post.source}] {a.post.title}: {a.summary[:100]}"
            for a in analyses
            if a.summary
        )

        if not posts_summary:
            return "今日暂无足够数据生成趋势观察。"

        cfg = Config()
        fast_llm = cfg.fast_llm
        llm_provider, model = fast_llm.split(":", 1) if ":" in fast_llm else ("openai", fast_llm)

        prompt = TREND_SUMMARY_PROMPT.format(posts_summary=posts_summary[:2000])
        messages = [{"role": "user", "content": prompt}]

        try:
            response = await create_chat_completion(
                messages=messages,
                model=model,
                temperature=0.5,
                max_tokens=500,
                llm_provider=llm_provider,
            )
            return response.strip()
        except Exception as e:
            logger.warning(f"Failed to generate trend summary: {e}")
            return "趋势摘要生成失败。"
