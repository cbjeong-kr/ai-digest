"""collect → filter → enrich → first-pass summary → pre-score → editor pass → Markdown."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .collectors import REGISTRY, make_client
from .collectors.sitemap import parse_article
from .config import Config
from .models import Digest, Item, Source
from .render import fallback_story, render_markdown
from .scoring import score_items, select_candidates
from .state import State
from .summarizer import ClaudeError, edit_digest, summarize
from . import memory
from .agent import run_agent

GROUP_RANK = {"company": 0, "community": 1}


def collect_all(sources: list[Source], since: datetime, log=print) -> tuple[list[Item], dict[str, str]]:
    """Run every collector in parallel; a failing source never stops the others."""
    failed: dict[str, str] = {}
    results: dict[str, list[Item]] = {}

    def run_one(source: Source, client: httpx.Client) -> list[Item]:
        collector = REGISTRY.get(source.type)
        if collector is None:
            raise ValueError(f"unknown source type '{source.type}'")
        items = collector(source, client, since)
        for item in items:
            item.source_weight = source.weight
        return items

    with make_client() as client, ThreadPoolExecutor(max_workers=8) as pool:
        futures = {s.id: (s, pool.submit(run_one, s, client)) for s in sources}
        for sid, (source, fut) in futures.items():
            try:
                results[sid] = fut.result()
                log(f"  ✓ {source.name}: {len(results[sid])}건")
            except Exception as e:  # noqa: BLE001 — isolate every source failure
                msg = f"{type(e).__name__}: {e}"[:200]
                failed[source.name] = msg
                log(f"  ✗ {source.name}: {msg}")
    # Keep config order (company blogs first) for de-duplication priority.
    items = [i for s in sources for i in results.get(s.id, [])]
    return items, failed


def enrich(items: list[Item], min_chars: int = 200) -> int:
    """Fetch the article page for company posts whose feed excerpt is too short to summarize well."""
    targets = [i for i in items if i.group == "company" and len(i.text) < min_chars]
    if not targets:
        return 0

    def fetch(item: Item, client: httpx.Client) -> bool:
        try:
            resp = client.get(item.url)
            resp.raise_for_status()
        except httpx.HTTPError:
            return False
        _, _, excerpt = parse_article(resp.text)
        if len(excerpt) > len(item.text):
            item.text = excerpt
            return True
        return False

    with make_client() as client, ThreadPoolExecutor(max_workers=8) as pool:
        return sum(pool.map(lambda i: fetch(i, client), targets))


def dedupe(items: list[Item], state: State) -> list[Item]:
    out, ids = [], set()
    for item in items:
        if item.id in ids or state.is_seen(item.id):
            continue
        ids.add(item.id)
        out.append(item)
    return out


def cap(items: list[Item], max_total: int) -> list[Item]:
    """Trim to max_total, keeping company posts before community items (stable within a group)."""
    if len(items) <= max_total:
        return items
    ranked = sorted(items, key=lambda i: GROUP_RANK.get(i.group, 9))
    keep = {id(i) for i in ranked[:max_total]}
    return [i for i in items if id(i) in keep]


def choose_stories(candidates: list[Item], strategies, log=print):
    """Try each (mode, fn) in order; fn() returns (headline, stories, trends). First success wins.
    Returns (mode, headline, stories, trends); ("score", "", [], []) when every strategy failed."""
    for mode, fn in strategies:
        try:
            headline, stories, trends = fn()
            if stories:
                return mode, headline, stories, trends
            log(f"  ! {mode}: 유효한 결과 없음")
        except ClaudeError as e:
            log(f"  ! {mode} 실패: {e}")
    return "score", "", [], []


def output_path(out_dir: Path, now: datetime) -> Path:
    path = out_dir / f"{now.astimezone():%Y-%m-%d}.md"
    if path.exists():  # second run on the same day: don't overwrite
        path = out_dir / f"{now.astimezone():%Y-%m-%d_%H%M}.md"
    return path


def run(
    config: Config,
    state: State,
    out_dir: Path,
    *,
    days: float | None = None,
    only: set[str] | None = None,
    top_n: int | None = None,
    summarize_items: bool = True,
    use_agent: bool = True,
    dry_run: bool = False,
    log=print,
) -> tuple[Digest, Path]:
    s = config.settings
    agent_cfg = s.agent_settings
    top_n = top_n or s.top_n
    prefs = memory.load_and_update(s.summary_model, dry_run=dry_run, log=log) if summarize_items else memory.Preferences()
    pref_text = prefs.prompt_text()
    if pref_text:
        log(f"적용할 선호: {' / '.join(prefs.applied_summary())}")
    now = datetime.now(timezone.utc)
    since = state.window_start(now, s.default_lookback_days, s.max_lookback_days, days)
    sources = [src for src in config.sources if src.enabled and (not only or src.id in only)]
    log(f"수집 기간: {since.astimezone():%Y-%m-%d %H:%M} 이후 · 소스 {len(sources)}곳")

    raw, failed = collect_all(sources, since, log)
    items = cap(dedupe(raw, state), s.max_items_total)
    log(f"새 항목 {len(items)}건 (수집 {len(raw)}건, 중복·기존 제외)")

    summarized = False
    if items and summarize_items:
        enriched = enrich(items)
        if enriched:
            log(f"본문 보강 {enriched}건")
        log(f"Claude 1차 요약 중 (model={s.summary_model})…")
        filled, errors = summarize(items, s.summary_model, s.summary_batch_size, log, preferences=pref_text)
        for err in errors:
            log(f"  ! {err}")
        summarized = filled > 0
        log(f"  1차 요약 완료 {filled}/{len(items)}건")

    score_items(items, s.score_weights)
    candidates = select_candidates(items, s.candidate_pool)

    mode, headline, stories, trends = "score", "", [], []
    if summarized and candidates:
        strategies = []
        if use_agent and agent_cfg.enabled:
            def agent_step():
                log(
                    f"에이전트: 후보 {len(candidates)}건 → TOP {top_n} 선정, 상위 {agent_cfg.research_top}건 취재·사실 확인 "
                    f"(최대 {agent_cfg.time_limit_min:g}분)…"
                )
                return run_agent(
                    candidates, s.summary_model, top_n, s.detailed_top, s.trend_count,
                    agent_cfg.research_top, pref_text, agent_cfg.time_limit_min, agent_cfg.max_budget_usd, log,
                )
            strategies.append(("agent", agent_step))

        def editor_step():
            log(f"편집장 패스: 후보 {len(candidates)}건에서 TOP {top_n} 선정 중…")
            return edit_digest(candidates, s.summary_model, top_n, s.detailed_top, s.trend_count, pref_text)
        strategies.append(("editor", editor_step))

        mode, headline, stories, trends = choose_stories(candidates, strategies, log)
        log(f"  선정 방식: {mode} · 뉴스 {len(stories)}개 · 트렌드 {len(trends)}개")
    if not stories:
        mode = "score"
        stories = [fallback_story(n, item) for n, item in enumerate(candidates[:top_n], 1)]

    digest = Digest(
        generated_at=now,
        since=since,
        collected=len(items),
        stories=stories,
        trends=trends,
        headline=headline,
        sources_used=[src.name for src in sources if src.name not in failed],
        failed_sources=failed,
        summarized=summarized or not items or not summarize_items,
        mode=mode,
        preferences_applied=prefs.applied_summary(),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_path(out_dir, now)
    md_path.write_text(render_markdown(digest, s.detailed_top), encoding="utf-8")

    if dry_run:
        log("dry-run: 상태(state.json)를 갱신하지 않았습니다.")
    elif items and summarize_items and not summarized:
        log("요약에 실패해 상태를 갱신하지 않았습니다. 다음 실행 때 같은 항목을 다시 시도합니다.")
    else:
        # Every considered item counts as seen, not just the TOP N, so it never resurfaces later.
        state.mark_seen((i.id for i in items), now)
        state.save(now)
    return digest, md_path
