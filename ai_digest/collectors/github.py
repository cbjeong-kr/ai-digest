"""GitHub: the daily Trending page and newly created AI repositories via the Search API."""
from __future__ import annotations

import re
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from ..models import Item, Source
from .base import clean_text, finalize, github_headers, parse_date, register


def _int(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def parse_trending(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    repos = []
    for row in soup.select("article.Box-row"):
        link = row.select_one("h2 a")
        if not link or not link.get("href"):
            continue
        full_name = link["href"].strip("/")
        desc = row.find("p")
        lang = row.select_one("[itemprop=programmingLanguage]")
        counters = row.select("a.Link--muted")
        today = row.select_one("span.float-sm-right")
        repos.append(
            {
                "full_name": full_name,
                "description": desc.get_text(" ", strip=True) if desc else "",
                "language": lang.get_text(strip=True) if lang else "",
                "stars": _int(counters[0].get_text()) if counters else 0,
                "stars_today": _int(today.get_text()) if today else 0,
            }
        )
    return repos


@register("github_trending")
def collect_trending(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    resp = client.get(source.url or "https://github.com/trending?since=daily")
    resp.raise_for_status()
    items = []
    for r in parse_trending(resp.text):
        text = r["description"]
        if r["language"]:
            text += f" (언어: {r['language']})"
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=r["full_name"],
                url=f"https://github.com/{r['full_name']}",
                text=clean_text(text),
                metrics={"stars": r["stars"], "stars_today": r["stars_today"]},
            )
        )
    return finalize(items, source, since)


@register("github_search")
def collect_search(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    """Repositories created inside the window, tagged with AI topics, ranked by stars."""
    topics = source.options.get("topics") or ["llm"]
    min_stars = int(source.options.get("min_stars", 50))
    created = since.strftime("%Y-%m-%d")
    by_name: dict[str, dict] = {}
    for topic in topics:
        q = f"topic:{topic} created:>={created} stars:>={min_stars}"
        resp = client.get(
            "https://api.github.com/search/repositories",
            params={"q": q, "sort": "stars", "order": "desc", "per_page": 20},
            headers=github_headers(),
        )
        if resp.status_code == 403:  # rate limited: keep what we have
            break
        resp.raise_for_status()
        for repo in resp.json().get("items", []):
            by_name.setdefault(repo["full_name"], repo)

    repos = sorted(by_name.values(), key=lambda r: r["stargazers_count"], reverse=True)
    items = []
    for repo in repos:
        text = repo.get("description") or ""
        if repo.get("topics"):
            text += " [topics: " + ", ".join(repo["topics"][:6]) + "]"
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=repo["full_name"],
                url=repo["html_url"],
                published=parse_date(repo.get("created_at")),
                text=clean_text(text),
                metrics={"stars": repo["stargazers_count"]},
            )
        )
    # Ranked by stars, not date: apply the window/limit without finalize's date sort.
    items = [i for i in items if i.published is None or i.published >= since]
    return items[: source.limit]
