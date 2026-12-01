"""Hacker News stories via the Algolia API, filtered to AI topics."""
from __future__ import annotations

from datetime import datetime

import httpx

from ..models import Item, Source
from .base import clean_text, is_ai_related, parse_date, register


@register("hackernews")
def collect_hn(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    min_points = int(source.options.get("min_points", 100))
    resp = client.get(
        "https://hn.algolia.com/api/v1/search",
        params={
            "tags": "story",
            "numericFilters": f"created_at_i>{int(since.timestamp())},points>={min_points}",
            "hitsPerPage": 300,
        },
    )
    resp.raise_for_status()
    hits = resp.json().get("hits", [])
    hits.sort(key=lambda h: h.get("points", 0), reverse=True)
    items = []
    for h in hits:
        title = h.get("title") or ""
        if source.keywords and not is_ai_related(title, h.get("story_text") or ""):
            continue
        discussion = f"https://news.ycombinator.com/item?id={h['objectID']}"
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=clean_text(title, 300),
                url=h.get("url") or discussion,
                published=parse_date(h.get("created_at_i")),
                text=clean_text(h.get("story_text") or ""),
                metrics={"points": h.get("points", 0), "comments": h.get("num_comments", 0), "discussion": discussion},
            )
        )
        if len(items) >= source.limit:
            break
    return items
