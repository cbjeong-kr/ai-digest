"""Core data types shared by collectors, summarizer and renderers."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

_TRACKING_PARAMS = re.compile(r"^(utm_|ref$|ref_src$|source$|fbclid$|gclid$)")


def normalize_url(url: str) -> str:
    """Canonical form used for de-duplication (drops tracking params, fragments, trailing slash)."""
    parts = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_PARAMS.match(k)])
    host = parts.netloc.lower().removeprefix("www.").replace("old.reddit.com", "reddit.com")
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", host, path, query, ""))


def item_id(url: str) -> str:
    return hashlib.sha1(normalize_url(url).encode()).hexdigest()[:12]


@dataclass
class Source:
    id: str
    name: str
    group: str  # "company" | "community"
    type: str
    url: str = ""
    limit: int = 10
    enabled: bool = True
    keywords: bool = False
    weight: float = 0.6  # source weight for scoring (0~1)
    options: dict = field(default_factory=dict)


@dataclass
class Item:
    source_id: str
    source_name: str
    group: str
    title: str
    url: str
    published: datetime | None = None
    text: str = ""  # short excerpt fed to the summarizer
    metrics: dict = field(default_factory=dict)  # e.g. {"stars": 120, "points": 300}
    # filled by the first-pass summarizer
    title_ko: str = ""
    summary_ko: str = ""  # one sentence
    importance: int = 0  # impact 1~5
    tags: list[str] = field(default_factory=list)
    # filled by scoring
    source_weight: float = 0.6
    buzz: float = 0.0
    score: float = 0.0

    @property
    def id(self) -> str:
        return item_id(self.url)

    @property
    def display_title(self) -> str:
        return self.title_ko or self.title


@dataclass
class Story:
    """One news story in the TOP N; may merge several items covering the same event."""
    rank: int
    title: str
    summary: str
    why_hot: str
    items: list[Item]  # items[0] is the primary source
    tags: list[str] = field(default_factory=list)
    research: str = ""  # agent's background/reaction notes ("더 알아보기")
    extra_links: list[tuple[str, str]] = field(default_factory=list)  # (label, url) found while researching

    @property
    def primary(self) -> Item:
        return self.items[0]


@dataclass
class Trend:
    name: str
    description: str
    items: list[Item]


@dataclass
class Digest:
    generated_at: datetime
    since: datetime
    collected: int  # new items considered this run
    stories: list[Story]
    trends: list[Trend] = field(default_factory=list)
    headline: str = ""
    sources_used: list[str] = field(default_factory=list)
    failed_sources: dict[str, str] = field(default_factory=dict)
    summarized: bool = True  # first-pass summaries available
    mode: str = "agent"  # how the TOP N was chosen: "agent" | "editor" | "score"
    preferences_applied: list[str] = field(default_factory=list)
