"""Hugging Face: trending models, trending Spaces and Daily Papers."""
from __future__ import annotations

from datetime import datetime, timedelta

import httpx

from ..models import Item, Source
from .base import clean_text, parse_date, register

API = "https://huggingface.co/api"
_NOISE_TAGS = ("region:", "endpoints_compatible", "autotrain_compatible", "text-generation-inference", "safetensors")


def _model_card_excerpt(client: httpx.Client, model_id: str) -> str:
    try:
        resp = client.get(f"https://huggingface.co/{model_id}/raw/main/README.md")
        if resp.status_code != 200:
            return ""
        text = resp.text
        if text.startswith("---"):  # drop YAML front matter
            end = text.find("\n---", 3)
            text = text[end + 4 :] if end != -1 else text
        return clean_text(text, 600)
    except httpx.HTTPError:
        return ""


@register("hf_models")
def collect_models(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    resp = client.get(f"{API}/models", params={"sort": "trendingScore", "limit": source.limit})
    resp.raise_for_status()
    items = []
    for m in resp.json()[: source.limit]:
        tags = [t for t in m.get("tags", []) if not t.startswith(_NOISE_TAGS)][:8]
        meta = f"task: {m.get('pipeline_tag') or '-'}; tags: {', '.join(tags)}"
        card = _model_card_excerpt(client, m["id"])
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=m["id"],
                url=f"https://huggingface.co/{m['id']}",
                text=clean_text(f"{meta}. {card}"),
                metrics={"likes": m.get("likes", 0), "downloads": m.get("downloads", 0)},
            )
        )
    return items


@register("hf_spaces")
def collect_spaces(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    resp = client.get(f"{API}/spaces", params={"sort": "trendingScore", "limit": source.limit, "full": "true"})
    resp.raise_for_status()
    items = []
    for s in resp.json()[: source.limit]:
        card = s.get("cardData") or {}
        desc = card.get("short_description") or card.get("title") or ""
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=s["id"],
                url=f"https://huggingface.co/spaces/{s['id']}",
                text=clean_text(f"{desc} (sdk: {s.get('sdk', '-')})"),
                metrics={"likes": s.get("likes", 0)},
            )
        )
    return items


@register("hf_papers")
def collect_papers(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    # Daily Papers is curated in day-sized batches with no weekend issues, so allow a few days of slack;
    # the seen-state filter prevents the same paper from appearing twice.
    window_start = since - timedelta(days=int(source.options.get("slack_days", 3)))
    resp = client.get(f"{API}/daily_papers", params={"limit": 100})
    resp.raise_for_status()
    papers = []
    for entry in resp.json():
        paper = entry.get("paper") or {}
        published = parse_date(entry.get("publishedAt") or paper.get("publishedAt"))
        if published and published < window_start:
            continue
        papers.append((paper.get("upvotes", 0), published, paper, entry))
    papers.sort(key=lambda p: p[0], reverse=True)
    items = []
    for upvotes, published, paper, entry in papers[: source.limit]:
        abstract = paper.get("ai_summary") or paper.get("summary") or entry.get("summary") or ""
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=clean_text(paper.get("title") or entry.get("title"), 300),
                url=f"https://huggingface.co/papers/{paper['id']}",
                published=published,
                text=clean_text(abstract),
                metrics={"upvotes": upvotes},
            )
        )
    return items
