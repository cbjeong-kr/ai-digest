"""Sites without RSS: find recently modified pages via sitemap.xml, then read each page's metadata.

Options (config/sources.yaml):
  path_pattern     regex a URL must match (e.g. "/news/[^/]+$")
  exclude_pattern  regex for URLs to skip (index/category pages)
  max_fetch        max article pages fetched per run (default 15)
"""
from __future__ import annotations

import re
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from ..models import Item, Source
from .base import clean_text, finalize, parse_date, register

_URL_RE = re.compile(r"<url>\s*<loc>\s*([^<\s]+)\s*</loc>\s*(?:<lastmod>\s*([^<\s]+)\s*</lastmod>)?", re.S)


def parse_sitemap(xml: str) -> list[tuple[str, datetime | None]]:
    return [(loc, parse_date(lastmod)) for loc, lastmod in _URL_RE.findall(xml)]


def parse_article(html: str) -> tuple[str, datetime | None, str]:
    """Return (title, published, excerpt) from an article page."""
    soup = BeautifulSoup(html, "html.parser")

    def meta(*names: str) -> str:
        for n in names:
            tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if tag and tag.get("content"):
                return tag["content"].strip()
        return ""

    title = meta("og:title", "twitter:title") or (soup.title.get_text(strip=True) if soup.title else "")
    published = parse_date(meta("article:published_time", "datePublished"))
    if published is None:
        m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
        published = parse_date(m.group(1)) if m else None
    body = ""
    for container in (soup.find("article"), soup.find("main"), soup.body or soup):
        if container is None:
            continue
        paragraphs = [p.get_text(" ", strip=True) for p in container.find_all("p")]
        body = " ".join(p for p in paragraphs if len(p) > 40)
        if len(body) >= 200:
            break
    return clean_text(title, 300), published, clean_text(body or meta("og:description", "description"))


@register("sitemap")
def collect_sitemap(source: Source, client: httpx.Client, since: datetime) -> list[Item]:
    opts = source.options
    include = re.compile(opts.get("path_pattern", ".*"))
    exclude = re.compile(opts["exclude_pattern"]) if opts.get("exclude_pattern") else None
    max_fetch = int(opts.get("max_fetch", 15))

    resp = client.get(source.url)
    resp.raise_for_status()
    candidates = [
        (loc, lastmod)
        for loc, lastmod in parse_sitemap(resp.text)
        if include.search(loc) and not (exclude and exclude.search(loc)) and (lastmod is None or lastmod >= since)
    ]
    # Without lastmod we cannot pre-filter; newest-modified first otherwise.
    candidates.sort(key=lambda c: c[1].timestamp() if c[1] else 0, reverse=True)

    items = []
    for loc, lastmod in candidates[:max_fetch]:
        try:
            page = client.get(loc)
            page.raise_for_status()
        except httpx.HTTPError:
            continue
        title, published, excerpt = parse_article(page.text)
        # Index/category pages carry no publish date; real articles do.
        if not title or (published is None and opts.get("require_date", True)):
            continue
        items.append(
            Item(
                source_id=source.id,
                source_name=source.name,
                group=source.group,
                title=title,
                url=loc,
                published=published or lastmod,
                text=excerpt,
            )
        )
    return finalize(items, source, since)
