"""Configuration for Daily Tech Briefing."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = os.getenv("BRIEFING_OUTPUT_DIR", str(BASE_DIR / "outputs" / "daily_briefing"))
DB_PATH = os.getenv("BRIEFING_DB_PATH", str(BASE_DIR / "outputs" / "daily_briefing" / "briefing.db"))

BRIEFING_CONFIG = {
    "domains": ["AI", "金融科技", "软件工程"],
    "domain_keywords": {
        "AI": [
            "artificial intelligence", "machine learning", "deep learning", "LLM",
            "large language model", "GPT", "transformer", "neural network",
            "computer vision", "NLP", "reinforcement learning", "diffusion",
            "generative AI", "RAG", "fine-tuning", "agents", "multimodal",
        ],
        "金融科技": [
            "fintech", "quantitative", "trading", "blockchain", "defi",
            "payment", "banking", "risk management", "algorithmic trading",
            "cryptocurrency", "smart contract", "financial modeling",
        ],
        "软件工程": [
            "software engineering", "architecture", "distributed systems",
            "microservices", "devops", "CI/CD", "testing", "refactoring",
            "performance", "scalability", "database", "API design",
            "open source", "developer tools", "programming language",
        ],
    },
    "sources": {
        "hackernews": {
            "enabled": True,
            "min_score": 10,
            "max_items": 30,
        },
        "arxiv": {
            "enabled": True,
            "categories": ["cs.AI", "cs.LG", "cs.CL", "q-fin.CP", "cs.SE"],
            "max_results": 20,
        },
        "github_trending": {
            "enabled": True,
            "languages": ["python", "typescript", "rust", "go"],
            "max_items": 20,
        },
    },
    "analysis": {
        "max_posts_per_run": 50,
        "value_threshold": "medium",
        "concurrency": 3,
    },
    "output_dir": OUTPUT_DIR,
    "db_path": DB_PATH,
    "schedule_time": "08:00",
}
