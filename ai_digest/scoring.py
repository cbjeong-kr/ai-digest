"""Deterministic pre-score: impact (Claude 1~5) + buzz (community reaction) + source weight.

    score = w_impact × impact + w_buzz × buzz + w_source × source_weight     (all in 0~1)

Buzz is log-scaled against a reference value per metric (reaching the reference = 1.0), so
"1,000 HN points" and "2,000 GitHub stars today" count as equally hot.
"""
from __future__ import annotations

import math

from .models import Item

# metric → value that counts as maximal buzz. Checked in this order; the first present metric wins.
BUZZ_REFERENCE = [
    ("stars_today", 2000),  # GitHub Trending: stars gained today
    ("points", 1000),       # Hacker News / Reddit score
    ("upvotes", 100),       # HF Daily Papers
    ("likes", 3000),        # HF models / Spaces
    ("stars", 3000),        # newly created GitHub repos (total stars)
]
NO_METRIC_BUZZ = {"company": 0.5, "community": 0.3}
DEFAULT_WEIGHTS = {"impact": 0.5, "buzz": 0.3, "source": 0.2}


def buzz(item: Item) -> float:
    for metric, ref in BUZZ_REFERENCE:
        value = item.metrics.get(metric)
        if isinstance(value, (int, float)) and value > 0:
            return min(1.0, math.log1p(value) / math.log1p(ref))
    return NO_METRIC_BUZZ.get(item.group, 0.3)


def impact(item: Item) -> float:
    """Claude's 1~5 importance as 0~1; unknown (not summarized) counts as neutral 0.5."""
    if not item.importance:
        return 0.5
    return (max(1, min(5, item.importance)) - 1) / 4


def score_items(items: list[Item], weights: dict | None = None) -> None:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    for item in items:
        item.buzz = buzz(item)
        item.score = round(w["impact"] * impact(item) + w["buzz"] * item.buzz + w["source"] * item.source_weight, 4)


def select_candidates(items: list[Item], pool: int) -> list[Item]:
    """Top `pool` items by score (stable for ties)."""
    return sorted(items, key=lambda i: i.score, reverse=True)[:pool]


def fmt_num(n: float) -> str:
    n = int(n)
    return f"{n / 1000:.1f}k" if n >= 10_000 else f"{n:,}"


def buzz_text(item: Item) -> str:
    """Human-readable reaction numbers, e.g. 'HN 991점 · 댓글 393'."""
    m = item.metrics
    parts = []
    if m.get("stars_today"):
        parts.append(f"GitHub ★ {fmt_num(m.get('stars', 0))} (오늘 +{fmt_num(m['stars_today'])})")
    elif m.get("stars"):
        parts.append(f"GitHub ★ {fmt_num(m['stars'])}")
    if m.get("points"):
        label = "HN" if item.source_id == "hackernews" else item.source_name
        parts.append(f"{label} {fmt_num(m['points'])}점")
    if m.get("comments"):
        parts.append(f"댓글 {fmt_num(m['comments'])}")
    if m.get("upvotes"):
        parts.append(f"추천 {fmt_num(m['upvotes'])}")
    if m.get("likes"):
        parts.append(f"좋아요 {fmt_num(m['likes'])}")
    if m.get("downloads"):
        parts.append(f"다운로드 {fmt_num(m['downloads'])}")
    return " · ".join(parts)
