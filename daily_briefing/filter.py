"""Domain filtering and value scoring using FAST_LLM for cost efficiency."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from gpt_researcher.config import Config
from gpt_researcher.utils.llm import create_chat_completion

from .config import BRIEFING_CONFIG
from .crawlers.base import PostItem

logger = logging.getLogger(__name__)


@dataclass
class FilterResult:
    """Result of filtering a post."""

    post: PostItem
    domain: str  # matched domain or "other"
    value_level: str  # "high" / "medium" / "low"
    reason: str  # brief explanation


FILTER_SYSTEM_PROMPT = """你是一个技术内容分析师。你的任务是判断一段内容是否与特定技术领域相关，并评估其潜在价值。

目标领域:
{domains}

领域关键词参考:
{domain_keywords}

你必须仅返回以下格式的合法 JSON：
{{
    "domain": "<匹配的领域，或 'other'>",
    "value_level": "<high|medium|low>",
    "reason": "<一句话中文解释>"
}}

价值标准:
- high: 突破性研究、重要开源发布、具有广泛影响的新技术
- medium: 实用的技术方案、有趣的项目、扎实的工程贡献
- low: 增量更新、小众话题、实用价值有限、或与目标领域无关
"""

FILTER_USER_PROMPT = """评估以下内容:

标题: {title}
来源: {source}
摘要: {summary}
元数据: {metadata}
"""


async def filter_posts(posts: list[PostItem]) -> list[FilterResult]:
    """Filter and score a batch of posts using FAST_LLM.

    Processes posts in batches to be cost-effective while using LLM
    for nuanced domain matching and value assessment.

    Returns:
        List of FilterResult for all posts.
    """
    cfg = Config()
    fast_llm = cfg.fast_llm
    llm_provider, model = fast_llm.split(":", 1) if ":" in fast_llm else ("openai", fast_llm)

    domains = BRIEFING_CONFIG["domains"]
    domain_keywords = BRIEFING_CONFIG["domain_keywords"]

    system_prompt = FILTER_SYSTEM_PROMPT.format(
        domains=", ".join(domains),
        domain_keywords=json.dumps(domain_keywords, ensure_ascii=False, indent=2),
    )

    results: list[FilterResult] = []
    for post in posts:
        try:
            result = await _filter_single_post(
                post, system_prompt, llm_provider, model
            )
            results.append(result)
        except Exception as e:
            logger.warning(f"Filter failed for '{post.title}': {e}")
            results.append(FilterResult(
                post=post, domain="other", value_level="low", reason=f"Filter error: {e}"
            ))

    high = sum(1 for r in results if r.value_level == "high")
    medium = sum(1 for r in results if r.value_level == "medium")
    low = sum(1 for r in results if r.value_level == "low")
    logger.info(f"Filter results: {high} high, {medium} medium, {low} low (total {len(results)})")

    return results


async def _filter_single_post(
    post: PostItem, system_prompt: str, llm_provider: str, model: str
) -> FilterResult:
    """Filter a single post using LLM."""
    metadata_str = json.dumps(post.metadata, ensure_ascii=False)[:200]
    user_prompt = FILTER_USER_PROMPT.format(
        title=post.title,
        source=post.source,
        summary=post.summary[:300],
        metadata=metadata_str,
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    response = await create_chat_completion(
        messages=messages,
        model=model,
        temperature=0.1,
        max_tokens=200,
        llm_provider=llm_provider,
    )

    try:
        cleaned = response.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1].rsplit("```", 1)[0]
        data = json.loads(cleaned)
        return FilterResult(
            post=post,
            domain=data.get("domain", "other"),
            value_level=data.get("value_level", "low"),
            reason=data.get("reason", ""),
        )
    except (json.JSONDecodeError, KeyError) as e:
        logger.debug(f"Failed to parse filter response for '{post.title}': {response}")
        return FilterResult(
            post=post, domain="other", value_level="medium",
            reason=f"Parse error, defaulting to medium: {e}"
        )


def apply_threshold(results: list[FilterResult], threshold: str = "medium") -> list[FilterResult]:
    """Filter results by value threshold.

    Args:
        results: List of filter results.
        threshold: Minimum value level to keep ("high" or "medium").

    Returns:
        Filtered list with only posts meeting the threshold.
    """
    levels = {"high": 3, "medium": 2, "low": 1}
    min_level = levels.get(threshold, 2)
    return [r for r in results if levels.get(r.value_level, 0) >= min_level]
