"""Loads config/sources.yaml into Source objects and settings."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .models import Source

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "sources.yaml"

_SOURCE_FIELDS = {"id", "name", "group", "type", "url", "limit", "enabled", "keywords", "weight"}
DEFAULT_WEIGHT = {"company": 0.7, "community": 0.6}


@dataclass
class Settings:
    max_lookback_days: int = 7
    default_lookback_days: int = 1
    max_items_total: int = 80
    summary_model: str = "sonnet"
    summary_batch_size: int = 25
    retention_days: int = 7
    top_n: int = 10
    detailed_top: int = 3
    trend_count: int = 5
    candidate_pool: int = 40
    score_weights: dict = field(default_factory=lambda: {"impact": 0.5, "buzz": 0.3, "source": 0.2})
    agent: dict = field(default_factory=dict)

    @property
    def agent_settings(self) -> "AgentSettings":
        return AgentSettings(**(self.agent or {}))


@dataclass
class AgentSettings:
    enabled: bool = True
    research_top: int = 3
    time_limit_min: float = 15
    max_budget_usd: float = 5


@dataclass
class Config:
    settings: Settings
    sources: list[Source] = field(default_factory=list)


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    settings = Settings(**(raw.get("settings") or {}))
    sources = []
    for entry in raw.get("sources") or []:
        known = {k: v for k, v in entry.items() if k in _SOURCE_FIELDS}
        options = {k: v for k, v in entry.items() if k not in _SOURCE_FIELDS}
        known.setdefault("weight", DEFAULT_WEIGHT.get(known.get("group"), 0.6))
        sources.append(Source(**known, options=options))
    ids = [s.id for s in sources]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate source ids in {path}: {sorted(dupes)}")
    return Config(settings=settings, sources=sources)
