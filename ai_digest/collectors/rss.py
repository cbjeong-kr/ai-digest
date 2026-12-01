"""RSS/Atom feeds (company blogs, Reddit top feeds)."""
from __future__ import annotations

from datetime import datetime

import feedparser
import httpx

from ..models import Item, Source
from .base import clean_text, finalize, parse_date, register


@register("rss")
def collect_rss(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    resp = client.get(source.url)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    if feed.bozo and not feed.entries:
        raise ValueError(f"unparseable feed: {feed.bozo_exception}")
    items = []
    for e in feed.entries:
        link = e.get("link")
        title = clean_text(e.get("title"), 300)
        if not link or not title:
            continue
        published = parse_date(e.get("published_parsed") or e.get("updated_parsed") or e.get("published"))
        body = e.get("summary") or ""
        if not body and e.get("content"):
            body = e.content[0].get("value", "")
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=title,
                url=link,
                published=published,
                text=clean_text(body),
            )
        )
    return finalize(items, source, since)
