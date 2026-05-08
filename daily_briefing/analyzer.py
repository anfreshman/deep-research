"""Deep analysis module using GPTResearcher for each post."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from gpt_researcher import GPTResearcher
from gpt_researcher.config import Config
from gpt_researcher.utils.llm import create_chat_completion

from .config import BRIEFING_CONFIG
from .crawlers.base import PostItem
from .filter import FilterResult

logger = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    """Result of deep analysis on a single post."""

    post: PostItem
    domain: str
    value_score: float
    summary: str
    key_findings: list[str] = field(default_factory=list)
    tech_tags: list[str] = field(default_factory=list)
    full_report: str = ""
    analyzed_at: str = ""
    error: str = ""


EXTRACTION_PROMPT = """根据以下关于一篇技术帖子/论文的研究报告，提取结构化信息。

重要：summary 和 key_findings 必须使用中文填写。tech_tags 可以用英文。

原始标题: {title}
来源: {source}
领域: {domain}

研究报告:
{report}

仅返回合法 JSON，summary 和 key_findings 必须是中文：
{{
    "value_score": <1-10 整数，内容的价值/影响力评分>,
    "summary": "<2-3句中文，总结核心价值>",
    "key_findings": ["<中文发现1>", "<中文发现2>", "<中文发现3>"],
    "tech_tags": ["<英文标签1>", "<英文标签2>", "<英文标签3>"]
}}
"""


async def analyze_post(filter_result: FilterResult) -> AnalysisResult:
    """Perform deep analysis on a single post using GPTResearcher.

    This will:
    1. Use the post URL as source
    2. Search for additional context and verification
    3. Generate a comprehensive analysis report
    4. Extract structured findings from the report
    """
    post = filter_result.post
    domain = filter_result.domain

    logger.info(f"Analyzing: [{post.source}] {post.title}")

    try:
        query = _build_research_query(post, domain)

        researcher = GPTResearcher(
            query=query,
            source_urls=[post.url],
            complement_source_urls=True,
            report_type="research_report",
            report_source="web",
            verbose=False,
        )

        await researcher.conduct_research()
        report = await researcher.write_report()

        if not report or len(report) < 100:
            return AnalysisResult(
                post=post,
                domain=domain,
                value_score=0,
                summary="Analysis produced insufficient content",
                full_report=report or "",
                analyzed_at=datetime.now(timezone.utc).isoformat(),
                error="Report too short or empty",
            )

        structured = await _extract_structured_info(post, domain, report)

        return AnalysisResult(
            post=post,
            domain=domain,
            value_score=structured.get("value_score", 5),
            summary=structured.get("summary", ""),
            key_findings=structured.get("key_findings", []),
            tech_tags=structured.get("tech_tags", []),
            full_report=report,
            analyzed_at=datetime.now(timezone.utc).isoformat(),
        )

    except Exception as e:
        logger.error(f"Analysis failed for '{post.title}': {e}")
        return AnalysisResult(
            post=post,
            domain=domain,
            value_score=0,
            summary="",
            full_report="",
            analyzed_at=datetime.now(timezone.utc).isoformat(),
            error=str(e),
        )


async def analyze_batch(
    filter_results: list[FilterResult],
    concurrency: int | None = None,
) -> list[AnalysisResult]:
    """Analyze multiple posts with concurrency control.

    Args:
        filter_results: Posts that passed filtering.
        concurrency: Max concurrent analyses. Defaults to config value.

    Returns:
        List of analysis results.
    """
    if concurrency is None:
        concurrency = BRIEFING_CONFIG["analysis"].get("concurrency", 3)

    semaphore = asyncio.Semaphore(concurrency)
    results: list[AnalysisResult] = []

    async def _analyze_with_semaphore(fr: FilterResult) -> AnalysisResult:
        async with semaphore:
            return await analyze_post(fr)

    tasks = [_analyze_with_semaphore(fr) for fr in filter_results]
    results = await asyncio.gather(*tasks)

    success = sum(1 for r in results if not r.error)
    failed = sum(1 for r in results if r.error)
    logger.info(f"Analysis batch complete: {success} success, {failed} failed")

    return list(results)


def _build_research_query(post: PostItem, domain: str) -> str:
    """Build a research query tailored to the post content and domain."""
    base_query = f"深度分析以下内容的技术创新点、实际应用价值和行业影响: {post.title}。请务必使用中文撰写分析报告。"

    if post.source == "arxiv":
        return (
            f"{base_query}\n\n"
            f"这是一篇学术论文。请用中文重点分析：\n"
            f"1. 提出了什么新方法/理论\n"
            f"2. 相比现有方案的优势\n"
            f"3. 实际应用场景和潜力\n"
            f"4. 论文的局限性"
        )
    elif post.source == "github_trending":
        return (
            f"{base_query}\n\n"
            f"这是一个开源项目。请用中文重点分析：\n"
            f"1. 解决了什么问题\n"
            f"2. 技术架构和实现亮点\n"
            f"3. 与同类项目的对比\n"
            f"4. 适用场景和生产就绪程度"
        )
    else:
        return (
            f"{base_query}\n\n"
            f"请用中文从以下角度深度分析：\n"
            f"1. 核心技术创新点\n"
            f"2. 解决的实际问题\n"
            f"3. 对{domain}领域的影响\n"
            f"4. 潜在的风险和局限"
        )


async def _extract_structured_info(post: PostItem, domain: str, report: str) -> dict:
    """Extract structured information from the analysis report using LLM."""
    cfg = Config()
    fast_llm = cfg.fast_llm
    llm_provider, model = fast_llm.split(":", 1) if ":" in fast_llm else ("openai", fast_llm)

    prompt = EXTRACTION_PROMPT.format(
        title=post.title,
        source=post.source,
        domain=domain,
        report=report[:3000],
    )

    messages = [
        {"role": "user", "content": prompt},
    ]

    try:
        response = await create_chat_completion(
            messages=messages,
            model=model,
            temperature=0.1,
            max_tokens=500,
            llm_provider=llm_provider,
        )

        cleaned = response.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(cleaned)
    except Exception as e:
        logger.warning(f"Failed to extract structured info: {e}")
        return {
            "value_score": 5,
            "summary": report[:200],
            "key_findings": [],
            "tech_tags": [],
        }
