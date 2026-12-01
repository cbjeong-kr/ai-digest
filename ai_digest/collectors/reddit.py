"""Reddit top posts of the day via the official OAuth API (app-only, read-only).

Reddit blocks unauthenticated scripted access, so this needs a free "script" app from
https://www.reddit.com/prefs/apps and two environment variables:
  REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET
Options: subreddits (list), min_score (default 50).
"""
from __future__ import annotations

import os
from datetime import datetime

import httpx

from ..models import Item, Source
from .base import clean_text, parse_date, register

REDDIT_UA = "windows:ai-digest:0.1 (personal news digest)"


class RedditCredentialsMissing(RuntimeError):
    pass


def _token(client: httpx.Client) -> str:
    cid, secret = os.environ.get("REDDIT_CLIENT_ID"), os.environ.get("REDDIT_CLIENT_SECRET")
    if not cid or not secret:
        raise RedditCredentialsMissing(
            "Reddit은 비인증 접근을 차단합니다. REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET 환경변수를 설정하세요 (README 참고)."
        )
    resp = client.post(
        "https://www.reddit.com/api/v1/access_token",
        data={"grant_type": "client_credentials"},
        auth=(cid, secret),
        headers={"User-Agent": REDDIT_UA},
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


@register("reddit")
def collect_reddit(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    subreddits = source.options.get("subreddits") or []
    min_score = int(source.options.get("min_score", 50))
    token = _token(client)
    headers = {"Authorization": f"bearer {token}", "User-Agent": REDDIT_UA}
    posts = []
    for sub in subreddits:
        resp = client.get(f"https://oauth.reddit.com/r/{sub}/top", params={"t": "day", "limit": 25}, headers=headers)
        resp.raise_for_status()
        for child in resp.json().get("data", {}).get("children", []):
            p = child.get("data", {})
            if p.get("stickied") or p.get("over_18") or p.get("score", 0) < min_score:
                continue
            published = parse_date(p.get("created_utc"))
            if published and published < since:
                continue
            posts.append((sub, p, published))
    posts.sort(key=lambda x: x[1].get("score", 0), reverse=True)
    items = []
    for sub, p, published in posts[: source.limit]:
        permalink = f"https://www.reddit.com{p['permalink']}"
        text = p.get("selftext") or ""
        if not p.get("is_self") and p.get("url"):
            text = f"(링크: {p['url']}) {text}"
        items.append(
            Item(
                source_id=source.id,
                source_name=f"r/{sub}",
                group=source.group,
                title=clean_text(p.get("title"), 300),
                url=permalink,
                published=published,
                text=clean_text(text),
                metrics={"points": p.get("score", 0), "comments": p.get("num_comments", 0)},
            )
        )
    return items
