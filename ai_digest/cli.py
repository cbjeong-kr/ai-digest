"""Command-line entry point: python -m ai_digest [options]."""
from __future__ import annotations

import argparse
import re
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import DEFAULT_CONFIG, ROOT, load_config
from .notify import notify
from .pipeline import run
from .state import DEFAULT_STATE, State

LOG_DIR = ROOT / "logs"
_DATED = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def cleanup_old_files(folder: Path, pattern: str, days: int, today: date | None = None) -> list[Path]:
    """Delete files whose name starts with a date (YYYY-MM-DD…) older than `days` days.
    Files without a date prefix are never touched."""
    if days <= 0 or not folder.exists():
        return []
    cutoff = (today or date.today()) - timedelta(days=days)
    removed = []
    for path in folder.glob(pattern):
        m = _DATED.match(path.name)
        if not m:
            continue
        try:
            file_day = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        if file_day < cutoff:
            path.unlink(missing_ok=True)
            removed.append(path)
    return removed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ai_digest", description="AI 뉴스 수집 → 화제의 뉴스 TOP N + 기술 트렌드 마크다운")
    p.add_argument("--days", type=float, help="마지막 실행 시각 대신 최근 N일을 수집")
    p.add_argument("--top", type=int, help="화제 뉴스 개수 (기본: 설정의 top_n)")
    p.add_argument("--sources", help="특정 소스만 (쉼표로 구분한 id, 예: openai,anthropic)")
    p.add_argument("--no-summary", action="store_true", help="Claude 요약 생략 (수집·점수만)")
    p.add_argument("--no-agent", action="store_true", help="에이전트(웹 취재) 생략, 편집장 패스로 바로 선정 (빠름)")
    p.add_argument("--dry-run", action="store_true", help="state.json을 갱신하지 않음")
    p.add_argument("--notify", action="store_true", help="완료/실패 시 Windows 알림 표시")
    p.add_argument("--log", action="store_true", help="logs/YYYY-MM-DD.log 에도 기록")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="소스 설정 파일")
    p.add_argument("--state", type=Path, default=DEFAULT_STATE, help="상태 파일")
    p.add_argument("--out", type=Path, default=ROOT / "output", help="출력 폴더")
    p.add_argument("--list-sources", action="store_true", help="설정된 소스 목록 출력")
    p.add_argument(
        "--if-due", metavar="HH:MM",
        help="가장 최근 HH:MM 이후에 이미 성공한 실행이 있으면 건너뜀 (예약·로그인 트리거용, 하루 1회 보장)",
    )
    return p.parse_args(argv)


def latest_slot(now: datetime, hhmm: str) -> datetime:
    """Most recent occurrence of HH:MM (local time) at or before `now`."""
    hour, minute = (int(x) for x in hhmm.split(":"))
    slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return slot if slot <= now else slot - timedelta(days=1)


def is_due(last_run: datetime | None, now: datetime, hhmm: str) -> bool:
    """True unless a successful run already happened after the latest HH:MM slot."""
    return last_run is None or last_run < latest_slot(now, hhmm)


ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake(on: bool) -> None:
    """Ask Windows not to idle-sleep while a run is in progress (a sleeping PC kills the run midway).
    Lid close / power button still sleep the machine; the interrupted run is retried next time."""
    if sys.platform != "win32":
        return
    import ctypes

    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED if on else ES_CONTINUOUS
    ctypes.windll.kernel32.SetThreadExecutionState(flags)


class Logger:
    """Prints to the console (when there is one) and optionally appends to a daily log file."""

    def __init__(self, to_file: bool):
        self.path: Path | None = None
        if to_file:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            self.path = LOG_DIR / f"{datetime.now():%Y-%m-%d}.log"

    def __call__(self, msg: str = "") -> None:
        if sys.stdout is not None:  # None under pythonw.exe
            print(msg, flush=True)
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(f"[{datetime.now():%H:%M:%S}] {msg}\n")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Korean/emoji output on Windows consoles
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    log = Logger(args.log)
    config = load_config(args.config)
    days = config.settings.retention_days
    removed = cleanup_old_files(LOG_DIR, "*.log", days) + cleanup_old_files(args.out, "*.md", days)
    if removed:
        log(f"{days}일 지난 파일 {len(removed)}개 삭제: {', '.join(p.name for p in removed)}")

    if args.list_sources:
        for s in config.sources:
            flag = "" if s.enabled else "  (꺼짐)"
            log(f"{s.id:20} {s.group:10} {s.type:16} w={s.weight:.1f}  {s.name}{flag}")
        return 0

    only = None
    if args.sources:
        only = {x.strip() for x in args.sources.split(",") if x.strip()}
        unknown = only - {s.id for s in config.sources}
        if unknown:
            log(f"알 수 없는 소스 id: {', '.join(sorted(unknown))} (--list-sources 로 확인)")
            return 2

    state = State.load(args.state)
    if args.if_due:
        now = datetime.now().astimezone()
        if not is_due(state.last_run, now, args.if_due):
            log(
                f"[{now:%Y-%m-%d %H:%M}] 건너뜀: {latest_slot(now, args.if_due):%m/%d %H:%M} 이후 이미 실행됨 "
                f"(마지막 실행 {state.last_run.astimezone():%m/%d %H:%M})"
            )
            return 0

    log(f"=== AI Digest 실행 {datetime.now():%Y-%m-%d %H:%M} ===")
    keep_awake(True)
    try:
        digest, md_path = run(
            config,
            state,
            args.out,
            days=args.days,
            only=only,
            top_n=args.top,
            summarize_items=not args.no_summary,
            use_agent=not args.no_agent,
            dry_run=args.dry_run,
            log=log,
        )
    except Exception:  # noqa: BLE001 — report any crash in the log and as a notification
        log(traceback.format_exc())
        if args.notify:
            where = f"로그: {log.path}" if log.path else "콘솔 출력을 확인하세요"
            notify("AI 다이제스트 실행 실패", where, log.path)
        return 1
    finally:
        keep_awake(False)

    mode_note = {"agent": "", "editor": " (심층 취재 없이)", "score": " (점수 순 · 요약 단계 실패)"}.get(digest.mode, "")
    if args.no_agent or args.no_summary:
        mode_note = ""
    log(
        f"완료: 화제 뉴스 {len(digest.stories)}개 · 트렌드 {len(digest.trends)}개 · "
        f"실패 소스 {len(digest.failed_sources)}곳 · 선정 방식 {digest.mode}"
    )
    log(f"  결과: {md_path}")
    if args.notify:
        if digest.stories:
            body = f"화제 뉴스 {len(digest.stories)}개 · 트렌드 {len(digest.trends)}개 — 눌러서 열기"
        else:
            body = "새로 수집된 소식이 없습니다"
        notify(f"AI 다이제스트 완성{mode_note}", body, md_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
