"""Offline tests for v3: feedback memory, agent result validation, fallback chain, research rendering."""
from datetime import datetime, timezone

from ai_digest.agent import AGENT_SCHEMA, UNVERIFIED, build_agent_prompt, filter_links, parse_agent_result
from ai_digest.memory import FEEDBACK_HEADER, Preferences, load_and_update, new_feedback, parse_preferences
from ai_digest.models import Digest, Item, Story
from ai_digest.pipeline import choose_stories
from ai_digest.render import render_markdown
from ai_digest.summarizer import ClaudeError

NOW = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)


def mk(title, url, group="company", sid="s"):
    return Item(sid, sid.upper(), group, title, url, NOW, "excerpt")


# ── memory ──────────────────────────────────────────────────────────────────

def test_preferences_markdown_roundtrip_and_prompt():
    prefs = Preferences(more=[("로컬 LLM", "2026-12-01")], less=[("고객 사례 글", "2026-12-01")])
    md = prefs.to_markdown()
    assert "## 문체" in md and "- (없음)" in md
    back = parse_preferences(md)
    assert back == prefs
    assert back.prompt_text() == "- 더 보고 싶은 것: 로컬 LLM\n- 빼고 싶은 것: 고객 사례 글"
    assert back.applied_summary() == ["더 보기: 로컬 LLM", "빼기: 고객 사례 글"]


def test_parse_preferences_tolerates_hand_edits():
    text = "# 제목\n\n## 빼고 싶은 것\n\n* 마케팅 글\n- 행사 소식 (2026-11-02)\n\n## 모르는 섹션\n- 무시\n"
    prefs = parse_preferences(text)
    assert prefs.less == [("마케팅 글", ""), ("행사 소식", "2026-11-02")] and not prefs.more


def test_new_feedback_ignores_template():
    assert new_feedback(FEEDBACK_HEADER) == ""
    assert new_feedback(FEEDBACK_HEADER + "\n- 고객 사례 빼줘\n\n") == "- 고객 사례 빼줘"


def _paths(tmp_path):
    return dict(
        feedback_file=tmp_path / "feedback.md",
        preferences_file=tmp_path / "memory" / "preferences.md",
        feedback_log=tmp_path / "memory" / "feedback_log.md",
    )


def test_load_and_update_merges_logs_and_resets(tmp_path):
    p = _paths(tmp_path)
    p["feedback_file"].write_text(FEEDBACK_HEADER + "- 고객 사례 빼줘\n", encoding="utf-8")
    calls = []

    def fake_merge(current, feedback, model, today):
        calls.append(feedback)
        return Preferences(less=[("고객 사례 글", today)])

    prefs = load_and_update("sonnet", log=lambda *_: None, merge=fake_merge, **p)
    assert calls == ["- 고객 사례 빼줘"] and prefs.less[0][0] == "고객 사례 글"
    assert "고객 사례 글" in p["preferences_file"].read_text(encoding="utf-8")
    assert "- 고객 사례 빼줘" in p["feedback_log"].read_text(encoding="utf-8")
    assert p["feedback_file"].read_text(encoding="utf-8") == FEEDBACK_HEADER
    # Nothing new on the next run: no merge call, preferences come from the file.
    again = load_and_update("sonnet", log=lambda *_: None, merge=fake_merge, **p)
    assert len(calls) == 1 and again == prefs


def test_load_and_update_keeps_feedback_on_failure_and_in_dry_run(tmp_path):
    p = _paths(tmp_path)
    original = FEEDBACK_HEADER + "- 문장을 짧게\n"
    p["feedback_file"].write_text(original, encoding="utf-8")

    def failing(*_):
        raise ClaudeError("down")

    assert load_and_update("sonnet", log=lambda *_: None, merge=failing, **p).is_empty()
    assert p["feedback_file"].read_text(encoding="utf-8") == original

    merged = load_and_update("sonnet", dry_run=True, log=lambda *_: None,
                             merge=lambda *a: Preferences(style=[("짧은 문장", "2026-12-01")]), **p)
    assert merged.style and p["feedback_file"].read_text(encoding="utf-8") == original
    assert not p["preferences_file"].exists()


def test_missing_feedback_file_is_created(tmp_path):
    p = _paths(tmp_path)
    load_and_update("sonnet", log=lambda *_: None, merge=None, **p)
    assert p["feedback_file"].read_text(encoding="utf-8") == FEEDBACK_HEADER


# ── agent ───────────────────────────────────────────────────────────────────

def _candidates():
    return [mk(f"T{n}", f"https://e/{n}") for n in range(5)]


def _result(cands):
    def story(rank, item, research="", links=()):
        return {"rank": rank, "item_ids": [item.id], "title": item.title, "summary": "요약", "why_hot": "",
                "tags": [], "research": research, "extra_links": [{"label": l, "url": u} for l, u in links]}
    return {
        "headline": "h",
        "stories": [
            story(1, cands[0], "배경 설명 (사실확인불가)", [("공식 발표", "https://ok/1"), ("중복", "https://e/0"),
                                                       ("깨진 링크", "https://dead/1"), ("공식 발표 2", "https://ok/1")]),
            story(2, cands[1], "반응", [("a", "https://ok/a"), ("b", "https://ok/b"), ("c", "https://ok/c"), ("d", "https://ok/d")]),
            story(3, cands[2], "", [("javascript", "javascript:alert(1)")]),
            story(4, cands[3], "4위는 취재 대상 아님", [("x", "https://ok/x")]),
        ],
        "trends": [],
        "review_notes": ["수치 2곳 원문과 대조"],
    }


def test_parse_agent_result_filters_links_and_counts():
    cands = _candidates()
    headline, stories, trends, info = parse_agent_result(
        _result(cands), cands, top_n=10, trend_count=5, research_top=3, check=lambda url: url.startswith("https://ok/")
    )
    s1, s2, s3, s4 = stories
    assert s1.extra_links == [("공식 발표", "https://ok/1")]  # candidate URL, dead link and duplicate dropped
    assert len(s2.extra_links) == 3  # capped
    assert s3.extra_links == []  # non-http URL rejected at parse time
    assert s4.research == "" and s4.extra_links == []  # beyond research_top
    assert info["unverified"] == 1 and info["researched"] == 2 and info["review_notes"] == ["수치 2곳 원문과 대조"]


def test_filter_links_without_network_calls_check_only_for_kept_candidates():
    story = Story(1, "t", "s", "", [mk("A", "https://hf.co/Org/Model-GGUF")],
                  extra_links=[("self", "https://hf.co/Org/Model-GGUF"), ("case", "https://www.hf.co/org/model-gguf/")])
    checked = []
    dropped = filter_links([story], research_top=3, check=lambda u: checked.append(u) or True)
    assert dropped == 2 and checked == [] and story.extra_links == []


def test_agent_prompt_and_schema():
    prompt = build_agent_prompt(_candidates(), 10, 3, 5, research_top=3, preferences="- 빼고 싶은 것: 고객 사례")
    assert "1~3위 뉴스만 취재" in prompt and UNVERIFIED in prompt and "고객 사례" in prompt
    assert '"url": "https://e/0"' in prompt  # the agent needs the source URL to fetch the original
    props = AGENT_SCHEMA["properties"]["stories"]["items"]["properties"]
    assert "research" in props and "extra_links" in props and "review_notes" in AGENT_SCHEMA["properties"]


# ── fallback chain ──────────────────────────────────────────────────────────

def test_choose_stories_falls_back_in_order():
    story = Story(1, "t", "s", "", [mk("A", "https://e/a")])

    def agent():
        raise ClaudeError("timeout")

    def editor():
        return "h", [story], []

    assert choose_stories([], [("agent", agent), ("editor", editor)], log=lambda *_: None) == ("editor", "h", [story], [])
    assert choose_stories([], [("agent", lambda: ("", [], []))], log=lambda *_: None)[0] == "score"


# ── once-a-day guard (--if-due) ─────────────────────────────────────────────

def test_is_due_runs_once_per_slot():
    from datetime import timedelta
    from ai_digest.cli import is_due, latest_slot

    kst = timezone(timedelta(hours=9))
    at = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=kst)  # noqa: E731
    assert latest_slot(at(2, 7), "08:00") == at(1, 8)  # before 8:00 → yesterday's slot
    assert latest_slot(at(2, 8), "08:00") == at(2, 8)
    assert is_due(None, at(2, 7), "08:00")  # fresh install: run at first logon
    assert not is_due(at(1, 13, 45), at(2, 7), "08:00")  # booted before 8:00, already ran after yesterday's slot
    assert is_due(at(1, 13, 45), at(2, 8), "08:00")  # 8:00 trigger next day runs
    assert not is_due(at(2, 8, 3), at(2, 18), "08:00")  # evening reboot after the morning run: skip
    assert is_due(at(1, 7, 50), at(1, 9), "08:00")  # last run was before today's slot


# ── retention ───────────────────────────────────────────────────────────────

def test_cleanup_old_files_keeps_recent_and_undated(tmp_path):
    from datetime import date
    from ai_digest.cli import cleanup_old_files

    for name in ["2026-11-23.md", "2026-11-24_1345.md", "2026-11-25.md", "2026-12-01.md", "notes.md", "2026-13-99.md"]:
        (tmp_path / name).write_text("x", encoding="utf-8")
    removed = cleanup_old_files(tmp_path, "*.md", 7, today=date(2026, 12, 1))
    assert sorted(p.name for p in removed) == ["2026-11-23.md"]  # cutoff 11/24: older than 7 days only
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "2026-11-24_1345.md", "2026-11-25.md", "2026-12-01.md", "2026-13-99.md", "notes.md"]
    assert cleanup_old_files(tmp_path, "*.md", 0, today=date(2027, 1, 1)) == []  # 0 disables


# ── rendering ───────────────────────────────────────────────────────────────

def test_render_research_links_and_preferences():
    item = mk("A", "https://e/a")
    story = Story(1, "제목", "요약.", "이유", [item], research="배경 (사실확인불가)", extra_links=[("공식 발표", "https://ok/1")])
    d = Digest(NOW, NOW, collected=5, stories=[story], preferences_applied=["빼기: 고객 사례 글"])
    md = render_markdown(d)
    assert "- **더 알아보기:** 배경 (사실확인불가)" in md
    assert "[원문](https://e/a) · [공식 발표](https://ok/1)" in md
    assert "반영한 선호: 빼기: 고객 사례 글" in md
    assert "(사실확인불가) 표시는" in md
