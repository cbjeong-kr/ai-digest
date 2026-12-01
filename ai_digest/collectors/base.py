"""Shared helpers for collectors."""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

import httpx
from bs4 import BeautifulSoup

from ..models import Item, Source

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36 ai-digest/0.1"
)

# "AI" is matched case-sensitively so words like "said"/"maintain" never match.
_AI_CASE = re.compile(r"\b(AI|AGI|LLMs?|GPU|NLP|RAG|MCP)\b")
_AI_NOCASE = re.compile(
    r"\b(artificial intelligence|machine learning|deep learning|neural|transformer|diffusion|"
    r"language models?|foundation models?|gpt[-\w]*|claude|gemini|llama|mistral|qwen|deepseek|"
    r"openai|anthropic|hugging ?face|agents?|agentic|inference|fine-?tun\w*|embeddings?|"
    r"multimodal|reasoning model|chatbot|copilot|cuda|tensor\w*|pytorch|vllm|ollama|"
    r"text-to-\w+|speech-to-text|computer vision|robotics?|generative)\b",
    re.IGNORECASE,
)


def is_ai_related(*texts: str) -> bool:
    blob = " ".join(t for t in texts if t)
    return bool(_AI_CASE.search(blob) or _AI_NOCASE.search(blob))


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
        follow_redirects=True,
        timeout=httpx.Timeout(20.0, connect=10.0),
    )


def github_headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def clean_text(html_or_text: str | None, max_len: int = 700) -> str:
    if not html_or_text:
        return ""
    text = html_or_text
    if "<" in text and ">" in text:
        text = BeautifulSoup(text, "html.parser").get_text(" ")
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rsplit(" ", 1)[0] + "…"
    return text


def parse_date(value) -> datetime | None:
    """Parse RFC 822 / ISO-8601 strings, epoch numbers or time.struct_time into an aware UTC datetime."""
    if value is None or value == "":
        return None
    if hasattr(value, "tm_year"):  # time.struct_time from feedparser
        dt = datetime(*value[:6], tzinfo=timezone.utc)
    elif isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value, tz=timezone.utc)
    else:
        s = str(value).strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = parsedate_to_datetime(s)
            except (TypeError, ValueError):
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def finalize(items: list[Item], source: Source, since: datetime) -> list[Item]:
    """Apply the time window, optional AI keyword filter, newest-first ordering and the per-source limit.

    Items without a date (trending lists) are kept; the seen-state filter de-duplicates them across runs.
    """
    kept = [i for i in items if i.published is None or i.published >= since]
    if source.keywords:
        kept = [i for i in kept if is_ai_related(i.title, i.text)]
    dated = sorted((i for i in kept if i.published), key=lambda i: i.published, reverse=True)
    undated = [i for i in kept if not i.published]  # keep the source's own (rank) order
    return (dated + undated)[: source.limit]


Collector = Callable[[Source, httpx.Client, datetime], list[Item]]
REGISTRY: dict[str, Collector] = {}


def register(type_name: str):
    def deco(fn: Collector) -> Collector:
        REGISTRY[type_name] = fn
        return fn

    return deco
