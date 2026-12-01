"""Offline tests: parsing, filtering, state, ranking, summarizer result handling and rendering."""
from datetime import datetime, timedelta, timezone

import pytest

from ai_digest.collectors.base import finalize, is_ai_related, parse_date
from ai_digest.collectors.github import parse_trending
from ai_digest.collectors.sitemap import parse_article, parse_sitemap
from ai_digest.models import Digest, Item, Source, Story, Trend, item_id, normalize_url
from ai_digest.notify import toast_xml
from ai_digest.pipeline import cap, dedupe
from ai_digest.render import fallback_story, render_markdown
from ai_digest.scoring import buzz, buzz_text, score_items, select_candidates
from ai_digest.state import State
from ai_digest.summarizer import apply_results, build_editor_prompt, clean_env, parse_editor_result

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def mk(title="t", url="https://ex.com/a", group="company", sid="s", published=None, text="", importance=0):
    return Item(sid, sid.upper(), group, title, url, published, text, importance=importance)


def test_normalize_url_drops_tracking_and_unifies_reddit():
    assert normalize_url("https://www.Ex.com/a/?utm_source=x&id=1#frag") == "https://ex.com/a?id=1"
    assert item_id("https://old.reddit.com/r/x/1/") == item_id("https://reddit.com/r/x/1")


def test_parse_date_formats():
    assert parse_date("Tue, 24 Nov 2026 13:00:00 GMT") == datetime(2026, 11, 24, 13, tzinfo=timezone.utc)
    assert parse_date("2026-11-25T19:30:00Z") == datetime(2026, 11, 25, 19, 30, tzinfo=timezone.utc)
    assert parse_date(0) == datetime(1970, 1, 1, tzinfo=timezone.utc)
    assert parse_date("garbage") is None and parse_date(None) is None


def test_ai_keyword_filter():
    assert is_ai_related("New AI chip")
    assert is_ai_related("Fine-tuning Llama on a laptop")
    assert not is_ai_related("He said the mountain trail was maintained")


def test_finalize_window_keywords_limit():
    src = Source("s", "S", "company", "rss", limit=2, keywords=True)
    items = [
        mk("old AI", "https://e/1", published=NOW - timedelta(days=5)),
        mk("new AI", "https://e/2", published=NOW - timedelta(hours=1)),
        mk("newer LLM", "https://e/3", published=NOW),
        mk("cooking", "https://e/4", published=NOW),
        mk("undated agent", "https://e/5"),
    ]
    out = finalize(items, src, NOW - timedelta(days=1))
    assert [i.title for i in out] == ["newer LLM", "new AI"]


def test_sitemap_and_article_parsing():
    xml = "<urlset><url><loc>https://a.com/news/x</loc><lastmod>2026-11-29T10:00:00Z</lastmod></url><url><loc>https://a.com/y</loc></url></urlset>"
    assert parse_sitemap(xml) == [
        ("https://a.com/news/x", datetime(2026, 11, 29, 10, tzinfo=timezone.utc)),
        ("https://a.com/y", None),
    ]
    html = (
        '<html><head><meta property="og:title" content="Big launch">'
        '<meta property="article:published_time" content="2026-11-28T00:00:00Z"></head>'
        "<body><article><p>" + "Long paragraph about the launch. " * 10 + "</p></article></body></html>"
    )
    title, published, excerpt = parse_article(html)
    assert title == "Big launch" and published.day == 28 and excerpt.startswith("Long paragraph")


def test_parse_trending():
    html = """<article class="Box-row"><h2><a href="/org/repo">org / repo</a></h2>
      <p>An LLM agent toolkit</p><span itemprop="programmingLanguage">Python</span>
      <a class="Link--muted">12,345</a><a class="Link--muted">99</a>
      <span class="d-inline-block float-sm-right">1,234 stars today</span></article>"""
    [r] = parse_trending(html)
    assert r == {"full_name": "org/repo", "description": "An LLM agent toolkit", "language": "Python",
                 "stars": 12345, "stars_today": 1234}


def test_state_roundtrip_and_window(tmp_path):
    path = tmp_path / "state.json"
    st = State.load(path)
    assert st.window_start(NOW, 1, 7) == NOW - timedelta(days=1)
    st.mark_seen(["abc"], NOW)
    st.save(NOW)
    st2 = State.load(path)
    assert st2.is_seen("abc") and st2.last_run == NOW
    assert st2.window_start(NOW + timedelta(days=30), 1, 7) == NOW + timedelta(days=23)
    assert st2.window_start(NOW, 1, 7, override_days=3) == NOW - timedelta(days=3)


def test_dedupe_and_cap(tmp_path):
    st = State(tmp_path / "s.json")
    st.mark_seen([item_id("https://e/seen")], NOW)
    items = [mk(url="https://e/1"), mk(url="https://e/1/"), mk(url="https://e/seen"),
             mk(url="https://e/c", group="community")]
    out = dedupe(items, st)
    assert [i.url for i in out] == ["https://e/1", "https://e/c"]
    assert [i.group for i in cap(out, 1)] == ["company"]


def test_apply_results_clamps_and_ignores_unknown_ids():
    a = mk(url="https://e/a")
    filled = apply_results([a], [
        {"id": a.id, "title_ko": " 제목 ", "summary_ko": "요약", "importance": 9, "tags": ["LLM", "", "a", "b"]},
        {"id": "nope", "title_ko": "x", "summary_ko": "x", "importance": 3, "tags": []},
    ])
    assert filled == 1 and a.title_ko == "제목" and a.importance == 5 and a.tags == ["LLM", "a", "b"]


# ── scoring ─────────────────────────────────────────────────────────────────

def test_buzz_log_scale_and_defaults():
    hn = mk(group="community", sid="hackernews")
    hn.metrics = {"points": 1000}
    assert buzz(hn) == 1.0
    hn.metrics = {"points": 31}
    assert 0.45 < buzz(hn) < 0.55  # log scale: ~sqrt-ish of the reference counts as half
    hn.metrics = {"points": 50_000}
    assert buzz(hn) == 1.0  # capped
    assert buzz(mk(group="company")) == 0.5 and buzz(mk(group="community")) == 0.3
    gh = mk(group="community")
    gh.metrics = {"stars": 100_000, "stars_today": 2000}
    assert buzz(gh) == 1.0  # stars_today wins over the (huge) total


def test_score_and_candidates():
    lab = mk(url="https://e/lab", importance=5)
    lab.source_weight = 1.0
    hot = mk(url="https://e/hot", group="community", importance=3)
    hot.metrics, hot.source_weight = {"points": 1000}, 0.6
    meh = mk(url="https://e/meh", importance=1)
    meh.source_weight = 0.7
    score_items([lab, hot, meh])
    assert lab.score == pytest.approx(0.5 * 1 + 0.3 * 0.5 + 0.2 * 1.0)
    assert hot.score == pytest.approx(0.5 * 0.5 + 0.3 * 1.0 + 0.2 * 0.6)
    assert [i.url for i in select_candidates([meh, hot, lab], 2)] == ["https://e/lab", "https://e/hot"]


def test_buzz_text():
    hn = mk(sid="hackernews")
    hn.metrics = {"points": 991, "comments": 393, "discussion": "https://news.ycombinator.com/item?id=1"}
    assert buzz_text(hn) == "HN 991점 · 댓글 393"
    gh = mk()
    gh.metrics = {"stars": 330_300, "stars_today": 910}
    assert buzz_text(gh) == "GitHub ★ 330.3k (오늘 +910)"


# ── editor pass ─────────────────────────────────────────────────────────────

def _candidates():
    a, b, c = mk("A", "https://e/a"), mk("B", "https://e/b", group="community"), mk("C", "https://e/c")
    return [a, b, c]


def test_parse_editor_result_validates_and_merges():
    a, b, c = _candidates()
    result = {
        "headline": " 흐름 ",
        "stories": [
            {"rank": 2, "item_ids": [c.id], "title": "C 뉴스", "summary": "c", "why_hot": "", "tags": ["x y"]},
            {"rank": 1, "item_ids": [a.id, b.id, "ghost"], "title": "A+B 뉴스", "summary": "ab", "why_hot": "두 곳", "tags": []},
            {"rank": 3, "item_ids": [a.id], "title": "중복", "summary": "", "why_hot": "", "tags": []},  # a already used
            {"rank": 4, "item_ids": ["ghost"], "title": "유령", "summary": "", "why_hot": "", "tags": []},
        ],
        "trends": [
            {"name": "트렌드", "description": "설명", "item_ids": [b.id, c.id, "ghost"]},
            {"name": "", "description": "이름 없음", "item_ids": [a.id]},
        ],
    }
    headline, stories, trends = parse_editor_result(result, [a, b, c], top_n=10, trend_count=5)
    assert headline == "흐름"
    assert [(s.rank, s.title, [i.id for i in s.items]) for s in stories] == [
        (1, "A+B 뉴스", [a.id, b.id]),
        (2, "C 뉴스", [c.id]),
    ]
    assert stories[1].tags == ["xy"]
    assert len(trends) == 1 and [i.id for i in trends[0].items] == [b.id, c.id]


def test_parse_editor_result_caps_top_n():
    cands = [mk(str(n), f"https://e/{n}") for n in range(5)]
    result = {"headline": "", "trends": [], "stories": [
        {"rank": n + 1, "item_ids": [c.id], "title": c.title, "summary": "", "why_hot": "", "tags": []} for n, c in enumerate(cands)
    ]}
    _, stories, _ = parse_editor_result(result, cands, top_n=3, trend_count=5)
    assert [s.rank for s in stories] == [1, 2, 3]


def test_editor_prompt_contains_candidates_and_limits():
    a, b, c = _candidates()
    prompt = build_editor_prompt([a, b, c], top_n=10, detailed_top=3, trend_count=5)
    assert a.id in prompt and "최대 10개" in prompt and "3위까지" in prompt


def test_clean_env_strips_claude_session_vars(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")
    monkeypatch.setenv("CLAUDE_BIN", "keep")
    env = clean_env()
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_SESSION_ID" not in env and env["CLAUDE_BIN"] == "keep"


# ── rendering ───────────────────────────────────────────────────────────────

def _story(rank, title="제목", n=1):
    items = [mk(f"t{rank}-{k}", f"https://e/{rank}/{k}", sid=f"s{k}", published=NOW) for k in range(n)]
    return Story(rank=rank, title=title, summary=f"요약{rank}", why_hot=f"이유{rank}", items=items, tags=["LLM", "연구"])


def test_render_markdown_structure():
    stories = [_story(1, "첫 [뉴스]", n=2)] + [_story(r) for r in range(2, 5)]
    trend = Trend("에이전트 확산", "설명 두 문장.", stories[1].items)
    d = Digest(NOW, NOW - timedelta(days=1), collected=42, stories=stories, trends=[trend], headline="한 줄",
               sources_used=["OpenAI", "HN"], failed_sources={"Reddit": "blocked"})
    md = render_markdown(d, detailed_top=3)
    assert md.startswith("# AI 다이제스트 · 2026년 11월 30일")
    assert "수집한 42건 중 화제의 소식 4개" in md and "**이번 기간 한 줄 요약:** 한 줄" in md
    assert "1. [첫 \\[뉴스\\]](https://e/1/0) — S0 · S1" in md  # escaped link text, merged sources
    assert "## 🔥 화제의 뉴스 TOP 4" in md
    assert "- **왜 화제인가:** 이유1" in md and "[원문](https://e/1/0) · [t1-1](https://e/1/1)" in md
    assert "### 4. 제목\n\n**S0** · 11월 30일 — 요약4 [원문](https://e/4/0)" in md  # brief format below detailed_top
    assert "- **왜 화제인가:** 이유4" not in md
    assert "## 📈 이번 기간 기술 트렌드" in md and "### 에이전트 확산" in md
    assert "수집 출처: OpenAI, HN · 수집 실패: Reddit" in md
    assert "<" not in md.replace("<!--", "")  # no HTML tags for blog pasting
    assert "★" not in md


def test_render_empty_and_fallback():
    empty = render_markdown(Digest(NOW, NOW, collected=0, stories=[]))
    assert "새로 수집된 소식이 없습니다" in empty and "TOP" not in empty
    item = mk("Original", "https://e/x", text="excerpt " * 50)
    story = fallback_story(1, item)
    assert story.title == "Original" and story.summary.endswith("…") and story.items == [item]


def test_toast_xml_escapes_and_links_file(tmp_path):
    xml = toast_xml("A & B", "<본문>", tmp_path / "a b.md")
    assert "A &amp; B" in xml and "&lt;본문&gt;" in xml and "a%20b.md" in xml and 'activationType="protocol"' in xml
