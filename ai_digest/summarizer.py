"""Claude Code headless (`claude -p`) calls: first-pass summaries and the editor pass.

First pass: every new item gets a Korean title, a one-sentence summary, an impact score (1~5) and tags,
in batches. Editor pass: one call sees the top candidates together, merges items about the same
event, picks and ranks the TOP N stories, writes their copy and extracts technology trends.

Calls run with tools, MCP servers and user settings disabled and a JSON schema on the reply.
Any failure is reported to the caller, which falls back to deterministic output.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .models import Item, Story, Trend
from .scoring import buzz_text

TIMEOUT_SECONDS = 300

# ── first pass ──────────────────────────────────────────────────────────────

SUMMARY_SYSTEM = """너는 AI 업계 뉴스 큐레이터다. 입력으로 받은 각 항목을 한국어 독자를 위해 정리한다.

규칙:
- title_ko: 원제의 의미를 살린 자연스러운 한국어 제목(40자 이내). 제품·모델·회사명은 원문 표기 유지.
- summary_ko: 한 문장(80자 안팎). 무엇이 발표/공개되었는지 핵심만. 입력에 없는 사실은 지어내지 않는다.
  정보가 부족해도 "정보가 제목뿐" 같은 메타 언급은 하지 않는다.
  GitHub 저장소·Hugging Face 모델은 "무엇을 하는 프로젝트/모델인지"를 쓴다.
- importance (1~5, 업계 파급력):
  5 = 주요 기업의 신규 프런티어 모델·핵심 제품 출시, 업계 판도를 바꿀 발표
  4 = 의미 있는 제품 업데이트, 주목받는 연구 성과, 크게 화제가 된 오픈소스 공개
  3 = 알아둘 만한 기술 글·연구·도구
  2 = 소소한 업데이트, 틈새 주제, 고객 사례
  1 = AI와 관련이 약하거나 마케팅·행사 위주 글
- tags: 1~3개, 공백 없는 짧은 키워드 (예: "LLM", "에이전트", "오픈소스", "양자화", "연구").
- 모든 입력 id에 대해 정확히 하나씩 결과를 반환한다."""

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title_ko": {"type": "string"},
                    "summary_ko": {"type": "string"},
                    "importance": {"type": "integer", "minimum": 1, "maximum": 5},
                    "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
                },
                "required": ["id", "title_ko", "summary_ko", "importance", "tags"],
            },
        }
    },
    "required": ["items"],
}

# ── editor pass ─────────────────────────────────────────────────────────────

EDITOR_SYSTEM = """너는 한국어 AI 뉴스 블로그의 편집장이다. 후보 목록을 보고 이번 기간 '화제가 된 뉴스'와 '기술 흐름'을 고른다.
문체는 블로그 평서체("~했다", "~이다")로, 과장 없이 담백하게 쓴다. 입력에 없는 사실·수치는 절대 지어내지 않는다."""

EDITOR_INSTRUCTIONS = """아래 후보는 예비점수(score) 순으로 정렬되어 있다. score는 영향도·커뮤니티 반응(buzz)·출처 가중치를 합친 값이다.

해야 할 일:
1. 같은 사건·같은 발표를 다룬 후보들은 하나의 뉴스로 묶는다 (item_ids에 함께 넣고, 가장 공식적인 출처를 첫 번째로).
   여러 출처가 함께 다룬 소식은 그만큼 화제성이 높다고 보고 순위를 올린다.
2. 화제의 뉴스 최대 {top_n}개를 순위대로 고른다. score를 기본으로 하되, 여러 출처의 동시 보도와 업계 파급력을 고려한다.
   한 출처(예: GitHub Trending)가 TOP을 독차지하지 않도록 비슷한 항목이 많으면 대표만 고른다.
3. 각 뉴스:
   - title: 한국어 제목 (45자 이내)
   - summary: {detailed_top}위까지는 3문장, 그 아래는 1~2문장
   - why_hot: 왜 화제인지 한 문장. 근거는 입력의 반응 수치(buzz)나 다룬 출처 수만 사용한다. 수치가 없는 공식 발표는 발표의 파급력을 근거로 든다.
   - tags: 1~3개, 공백 없는 키워드
4. 기술 트렌드 3~{trend_count}개: 후보 전체(TOP에 들지 않은 항목 포함)에서 반복해서 나타나는 기술 흐름을 찾는다.
   - name: 트렌드 이름 (20자 이내), description: 2문장, item_ids: 관련 후보 2~4개
5. headline: 이번 기간 전체 흐름을 한 문장(80자 이내)으로.

후보:
{candidates}"""

EDITOR_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "stories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rank": {"type": "integer"},
                    "item_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "why_hot": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
                },
                "required": ["rank", "item_ids", "title", "summary", "why_hot", "tags"],
            },
        },
        "trends": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "item_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "description", "item_ids"],
            },
        },
    },
    "required": ["headline", "stories", "trends"],
}


class ClaudeError(RuntimeError):
    pass


# ── claude CLI plumbing ─────────────────────────────────────────────────────

def find_claude() -> str | None:
    """CLAUDE_BIN env var → `claude` on PATH → binary bundled with the VS Code extension."""
    if os.environ.get("CLAUDE_BIN"):
        return os.environ["CLAUDE_BIN"]
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    exe = "claude.exe" if sys.platform == "win32" else "claude"
    patterns = [
        str(home / ".local" / "bin" / exe),
        str(home / ".vscode" / "extensions" / "anthropic.claude-code-*" / "resources" / "native-binary" / exe),
        str(home / ".cursor" / "extensions" / "anthropic.claude-code-*" / "resources" / "native-binary" / exe),
    ]
    for pattern in patterns:
        matches = sorted(glob.glob(pattern), key=os.path.getmtime, reverse=True)
        if matches:
            return matches[0]
    return None


def clean_env() -> dict[str, str]:
    """Environment without variables of an enclosing Claude Code session, so runs from inside
    Claude Code behave exactly like runs from the Task Scheduler."""
    drop_prefixes = ("CLAUDE_CODE_", "CLAUDE_AGENT_")
    drop_exact = {"CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT"}
    return {k: v for k, v in os.environ.items() if k not in drop_exact and not k.startswith(drop_prefixes)}


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the process and its children. On Windows a plain kill() leaves grandchildren holding the
    output pipes, which makes the following communicate() block indefinitely."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    proc.kill()


def _run_with_timeout(cmd: list[str], stdin: str, cwd: str, timeout: float) -> tuple[int, str, str]:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", cwd=cwd, env=clean_env(), creationflags=flags,
    )
    try:
        stdout, stderr = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise ClaudeError(f"claude timed out after {int(timeout)}s") from e
    return proc.returncode, stdout or "", stderr or ""


def run_claude(prompt: str, schema: dict, model: str, claude_bin: str, system_prompt: str) -> dict:
    """Tool-less call; returns the structured output."""
    return run_claude_full(prompt, schema, model, claude_bin, system_prompt)[0]


def run_claude_full(
    prompt: str,
    schema: dict,
    model: str,
    claude_bin: str,
    system_prompt: str,
    *,
    tools: tuple[str, ...] = (),
    timeout: float = TIMEOUT_SECONDS,
    max_budget_usd: float | None = None,
) -> tuple[dict, dict]:
    """Run `claude -p` and return (structured_output, envelope). `tools` are the only built-in tools
    made available and pre-approved; with none, Claude can only answer."""
    tool_list = ",".join(tools)
    cmd = [
        claude_bin, "-p",
        "--output-format", "json",
        "--model", model,
        "--tools", tool_list,
        "--strict-mcp-config",
        "--setting-sources", "",
        "--no-session-persistence",
        "--system-prompt", system_prompt,
        "--json-schema", json.dumps(schema),
    ]
    if tools:
        cmd += ["--allowedTools", tool_list]
    if max_budget_usd:
        cmd += ["--max-budget-usd", str(max_budget_usd)]
    # Run from an empty temp dir so no project CLAUDE.md or settings leak into the prompt.
    with tempfile.TemporaryDirectory(prefix="ai-digest-", ignore_cleanup_errors=True) as cwd:
        returncode, stdout, stderr = _run_with_timeout(cmd, prompt, cwd, timeout)
    if returncode != 0:
        raise ClaudeError(f"claude exited {returncode}: {(stderr or stdout)[-500:]}")
    try:
        envelope = json.loads(stdout)
    except json.JSONDecodeError as e:
        raise ClaudeError(f"unexpected claude output: {stdout[:300]}") from e
    if envelope.get("is_error"):
        raise ClaudeError(f"claude reported an error: {str(envelope.get('result'))[:300]}")
    result = envelope.get("structured_output")
    if result is None:  # older CLIs: the JSON is in the text result
        try:
            result = json.loads(envelope.get("result") or "{}")
        except json.JSONDecodeError as e:
            raise ClaudeError(f"no structured output: {str(envelope.get('result'))[:300]}") from e
    return result, envelope


# ── first pass ──────────────────────────────────────────────────────────────

def _payload(item: Item) -> dict:
    data = {"id": item.id, "source": item.source_name, "title": item.title, "excerpt": item.text[:700]}
    metrics = {k: v for k, v in item.metrics.items() if isinstance(v, (int, float)) and v}
    if metrics:
        data["metrics"] = metrics
    return data


def _clean_tags(tags) -> list[str]:
    return [str(t).strip().replace(" ", "") for t in (tags or []) if str(t).strip()][:3]


def apply_results(batch: list[Item], results: list[dict]) -> int:
    """Copy model output onto items by id. Returns how many items were filled."""
    by_id = {i.id: i for i in batch}
    filled = 0
    for r in results:
        item = by_id.get(str(r.get("id")))
        if not item:
            continue
        item.title_ko = (r.get("title_ko") or "").strip()
        item.summary_ko = (r.get("summary_ko") or "").strip()
        try:
            item.importance = max(1, min(5, int(r.get("importance", 0))))
        except (TypeError, ValueError):
            item.importance = 0
        item.tags = _clean_tags(r.get("tags"))
        filled += 1
    return filled


def preference_block(preferences: str) -> str:
    if not preferences:
        return ""
    return (
        "\n\n사용자 선호 (영향도 판단에 반영: '빼고 싶은 것'에 해당하면 importance를 1~2로 낮추고, "
        "'더 보고 싶은 것'에 해당하면 한 단계 올린다. 사실과 다르게 쓰지는 않는다):\n" + preferences
    )


def summarize(items: list[Item], model: str, batch_size: int, log=print, preferences: str = "") -> tuple[int, list[str]]:
    """Fill title_ko/summary_ko/importance/tags in place. Returns (filled_count, errors)."""
    claude_bin = find_claude()
    if not claude_bin:
        return 0, ["claude CLI를 찾을 수 없습니다 (CLAUDE_BIN 환경변수로 지정 가능)"]
    filled, errors = 0, []
    batches = [items[i : i + batch_size] for i in range(0, len(items), batch_size)]
    for n, batch in enumerate(batches, 1):
        log(f"  1차 요약 {n}/{len(batches)} ({len(batch)}개)…")
        prompt = (
            "다음 AI 뉴스 항목들을 규칙에 따라 정리해줘."
            + preference_block(preferences)
            + "\n\n항목:\n"
            + json.dumps([_payload(i) for i in batch], ensure_ascii=False, indent=1)
        )
        try:
            result = run_claude(prompt, ITEM_SCHEMA, model, claude_bin, SUMMARY_SYSTEM)
            filled += apply_results(batch, result.get("items") or [])
        except (ClaudeError, json.JSONDecodeError, OSError) as e:
            errors.append(f"배치 {n}: {e}")
    return filled, errors


# ── editor pass ─────────────────────────────────────────────────────────────

def _candidate_payload(item: Item) -> dict:
    data = {
        "id": item.id,
        "source": item.source_name,
        "url": item.url,
        "title": item.display_title,
        "summary": item.summary_ko or item.text[:200],
        "impact": item.importance,
        "score": round(item.score, 3),
    }
    if item.published:
        data["date"] = item.published.strftime("%Y-%m-%d")
    if buzz_text(item):
        data["buzz"] = buzz_text(item)
    return data


def build_editor_prompt(candidates: list[Item], top_n: int, detailed_top: int, trend_count: int) -> str:
    return EDITOR_INSTRUCTIONS.format(
        top_n=top_n,
        detailed_top=detailed_top,
        trend_count=trend_count,
        candidates=json.dumps([_candidate_payload(i) for i in candidates], ensure_ascii=False, indent=1),
    )


def parse_editor_result(
    result: dict, candidates: list[Item], top_n: int, trend_count: int
) -> tuple[str, list[Story], list[Trend]]:
    """Validate the editor's JSON against the candidates: drop unknown ids, never use an item in
    two stories, renumber ranks and cap counts."""
    by_id = {i.id: i for i in candidates}
    used: set[str] = set()
    stories: list[Story] = []
    for s in sorted(result.get("stories") or [], key=lambda s: s.get("rank", 999)):
        ids = [str(x) for x in s.get("item_ids") or []]
        items = [by_id[i] for i in dict.fromkeys(ids) if i in by_id and i not in used]
        title = (s.get("title") or "").strip()
        if not items or not title:
            continue
        used.update(i.id for i in items)
        extra = []
        for link in s.get("extra_links") or []:
            url, label = str(link.get("url") or "").strip(), str(link.get("label") or "").strip()
            if url.startswith(("http://", "https://")) and label:
                extra.append((label, url))
        stories.append(
            Story(
                rank=len(stories) + 1,
                title=title,
                summary=(s.get("summary") or "").strip() or items[0].summary_ko,
                why_hot=(s.get("why_hot") or "").strip(),
                items=items,
                tags=_clean_tags(s.get("tags")) or items[0].tags,
                research=(s.get("research") or "").strip(),
                extra_links=extra,
            )
        )
        if len(stories) == top_n:
            break

    trends: list[Trend] = []
    for t in result.get("trends") or []:
        items = [by_id[i] for i in dict.fromkeys(str(x) for x in t.get("item_ids") or []) if i in by_id]
        name = (t.get("name") or "").strip()
        if items and name:
            trends.append(Trend(name=name, description=(t.get("description") or "").strip(), items=items[:4]))
        if len(trends) == trend_count:
            break
    return (result.get("headline") or "").strip(), stories, trends


def selection_preferences(preferences: str) -> str:
    if not preferences:
        return ""
    return (
        "\n\n사용자 선호 (선정과 문체에 반영한다. '빼고 싶은 것'에 해당하는 후보는 TOP에서 제외하고, "
        "'더 보고 싶은 것'은 비슷한 점수라면 우선한다):\n" + preferences
    )


def edit_digest(
    candidates: list[Item], model: str, top_n: int, detailed_top: int, trend_count: int, preferences: str = ""
) -> tuple[str, list[Story], list[Trend]]:
    """Run the editor pass. Raises ClaudeError on failure."""
    claude_bin = find_claude()
    if not claude_bin:
        raise ClaudeError("claude CLI를 찾을 수 없습니다")
    prompt = build_editor_prompt(candidates, top_n, detailed_top, trend_count) + selection_preferences(preferences)
    try:
        result = run_claude(prompt, EDITOR_SCHEMA, model, claude_bin, EDITOR_SYSTEM)
    except (json.JSONDecodeError, OSError) as e:
        raise ClaudeError(str(e)) from e
    return parse_editor_result(result, candidates, top_n, trend_count)
