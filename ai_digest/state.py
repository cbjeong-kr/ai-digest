"""Persists the last run time and which items have already been reported."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import ROOT

DEFAULT_STATE = ROOT / "data" / "state.json"
SEEN_RETENTION_DAYS = 30


class State:
    def __init__(self, path: Path = DEFAULT_STATE, last_run: datetime | None = None, seen: dict[str, str] | None = None):
        self.path = path
        self.last_run = last_run
        self.seen = seen or {}

    @classmethod
    def load(cls, path: Path = DEFAULT_STATE) -> "State":
        if not path.exists():
            return cls(path)
        raw = json.loads(path.read_text(encoding="utf-8"))
        last_run = datetime.fromisoformat(raw["last_run"]) if raw.get("last_run") else None
        return cls(path, last_run, raw.get("seen") or {})

    def is_seen(self, item_id: str) -> bool:
        return item_id in self.seen

    def mark_seen(self, item_ids, now: datetime) -> None:
        day = now.date().isoformat()
        for i in item_ids:
            self.seen.setdefault(i, day)

    def save(self, now: datetime) -> None:
        cutoff = (now - timedelta(days=SEEN_RETENTION_DAYS)).date().isoformat()
        self.seen = {k: v for k, v in self.seen.items() if v >= cutoff}
        self.last_run = now
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"last_run": now.astimezone(timezone.utc).isoformat(), "seen": self.seen}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def window_start(self, now: datetime, default_days: int, max_days: int, override_days: float | None = None) -> datetime:
        if override_days is not None:
            return now - timedelta(days=override_days)
        if self.last_run is None:
            return now - timedelta(days=default_days)
        return max(self.last_run, now - timedelta(days=max_days))
