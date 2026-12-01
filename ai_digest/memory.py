"""User feedback → remembered preferences.

The user writes free-form notes in feedback.md at any time. On the next run Claude merges them into
memory/preferences.md (three sections, one dated bullet per preference), the raw notes are appended
to memory/feedback_log.md and feedback.md is reset. preferences.md is plain Markdown the user may
edit by hand; it is parsed back on every run.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .config import ROOT
from .summarizer import ClaudeError, find_claude, run_claude

FEEDBACK_FILE = ROOT / "feedback.md"
MEMORY_DIR = ROOT / "memory"
PREFERENCES_FILE = MEMORY_DIR / "preferences.md"
FEEDBACK_LOG = MEMORY_DIR / "feedback_log.md"

FEEDBACK_HEADER = (
    "# AI 다이제스트 피드백\n\n"
    "아래에 자유롭게 적어 주세요. 예: \"고객 사례 글은 빼줘\", \"로컬 LLM 소식은 더 챙겨줘\", \"문장을 더 짧게\".\n"
    "다음 실행 때 memory/preferences.md 에 정리·반영되고 이 파일은 비워집니다.\n\n"
    "---\n"
)
SECTIONS = {"more": "더 보고 싶은 것", "less": "빼고 싶은 것", "style": "문체"}

MERGE_SYSTEM = "너는 사용자의 뉴스 취향을 기록하는 비서다. 사용자의 말에 없는 선호를 지어내지 않는다."
MERGE_PROMPT = """기존 선호 목록과 새 피드백을 합쳐 최신 선호 목록을 만들어라.

규칙:
- more(더 보고 싶은 주제), less(빼거나 줄이고 싶은 주제), style(문체·형식 요청)으로 분류한다.
- 각 항목 text는 짧은 명사구나 한 문장(30자 이내)으로 쓴다. 예: "로컬 LLM·양자화 소식", "고객 사례 글".
- 같은 뜻의 항목은 하나로 합친다. 새 피드백이 기존 항목과 충돌하면 새 피드백을 따르고 기존 항목은 뺀다.
- 기존 항목은 date를 그대로 두고, 새 항목의 date는 {today}로 한다.
- 특정 리포트의 특정 기사에 대한 의견은 그 기사가 속한 주제 수준의 선호로 일반화한다.
- 선호와 무관한 내용(인사, 질문 등)은 무시한다.

기존 선호:
{current}

새 피드백:
{feedback}"""

MERGE_SCHEMA = {
    "type": "object",
    "properties": {
        key: {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "date": {"type": "string"}},
                "required": ["text", "date"],
            },
        }
        for key in SECTIONS
    },
    "required": list(SECTIONS),
}


@dataclass
class Preferences:
    more: list[tuple[str, str]] = field(default_factory=list)  # (text, YYYY-MM-DD)
    less: list[tuple[str, str]] = field(default_factory=list)
    style: list[tuple[str, str]] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.more or self.less or self.style)

    def to_markdown(self) -> str:
        out = ["# 뉴스 선호 (AI 다이제스트가 피드백으로 관리 · 직접 고쳐도 됩니다)", ""]
        for key, title in SECTIONS.items():
            out += [f"## {title}", ""]
            entries = getattr(self, key)
            out += [f"- {text} ({date})" for text, date in entries] or ["- (없음)"]
            out.append("")
        return "\n".join(out)

    def prompt_text(self) -> str:
        """Compact form for prompts; empty string when there is nothing to apply."""
        lines = []
        for key, title in SECTIONS.items():
            entries = getattr(self, key)
            if entries:
                lines.append(f"- {title}: " + "; ".join(t for t, _ in entries))
        return "\n".join(lines)

    def applied_summary(self) -> list[str]:
        """Short labels for the report footer, e.g. ['더 보기: 로컬 LLM', '빼기: 고객 사례']."""
        labels = {"more": "더 보기", "less": "빼기", "style": "문체"}
        return [f"{labels[k]}: {t}" for k in SECTIONS for t, _ in getattr(self, k)]


_BULLET = re.compile(r"^\s*[-*]\s+(.+?)\s*(?:\((\d{4}-\d{2}-\d{2})\))?\s*$")


def parse_preferences(text: str) -> Preferences:
    prefs = Preferences()
    titles = {title: key for key, title in SECTIONS.items()}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = titles.get(line[3:].strip())
            continue
        m = _BULLET.match(line)
        if current and m and m.group(1) != "(없음)":
            getattr(prefs, current).append((m.group(1).strip(), m.group(2) or ""))
    return prefs


def new_feedback(text: str) -> str:
    """User-written part of feedback.md (everything after the template's '---' line)."""
    body = text.split("\n---\n", 1)[1] if "\n---\n" in text else text
    lines = [ln.rstrip() for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("<!--")]
    return "\n".join(lines).strip()


def merge_with_claude(current: Preferences, feedback: str, model: str, today: str) -> Preferences:
    claude_bin = find_claude()
    if not claude_bin:
        raise ClaudeError("claude CLI를 찾을 수 없습니다")
    prompt = MERGE_PROMPT.format(today=today, current=current.prompt_text() or "(없음)", feedback=feedback)
    result = run_claude(prompt, MERGE_SCHEMA, model, claude_bin, MERGE_SYSTEM)
    merged = Preferences()
    for key in SECTIONS:
        entries = []
        for e in result.get(key) or []:
            text = str(e.get("text") or "").strip()
            date = str(e.get("date") or "").strip()
            if text and not any(text == t for t, _ in entries):
                entries.append((text, date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) else today))
        setattr(merged, key, entries)
    return merged


def load_and_update(
    model: str,
    *,
    dry_run: bool = False,
    log=print,
    feedback_file: Path = FEEDBACK_FILE,
    preferences_file: Path = PREFERENCES_FILE,
    feedback_log: Path = FEEDBACK_LOG,
    merge=merge_with_claude,
) -> Preferences:
    """Load preferences, folding in any new feedback. Never raises: on failure the feedback stays in
    feedback.md for the next run and the existing preferences are used."""
    prefs = parse_preferences(preferences_file.read_text(encoding="utf-8")) if preferences_file.exists() else Preferences()
    if not feedback_file.exists():
        if not dry_run:
            feedback_file.write_text(FEEDBACK_HEADER, encoding="utf-8")
        return prefs

    feedback = new_feedback(feedback_file.read_text(encoding="utf-8"))
    if not feedback:
        return prefs
    log(f"새 피드백 반영 중: {feedback[:80]}{'…' if len(feedback) > 80 else ''}")
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        merged = merge(prefs, feedback, model, today)
    except (ClaudeError, OSError, ValueError) as e:
        log(f"  ! 피드백 정리 실패 (다음 실행 때 다시 시도): {e}")
        return prefs
    log(f"  선호 {len(merged.applied_summary())}개로 정리됨")
    if dry_run:
        log("  dry-run: preferences.md / feedback.md 는 바꾸지 않았습니다.")
        return merged
    preferences_file.parent.mkdir(parents=True, exist_ok=True)
    preferences_file.write_text(merged.to_markdown(), encoding="utf-8")
    with feedback_log.open("a", encoding="utf-8") as f:
        f.write(f"## {today}\n\n{feedback}\n\n")
    feedback_file.write_text(FEEDBACK_HEADER, encoding="utf-8")
    return merged
