"""Renders a Digest as blog-ready Markdown (standard syntax only, no HTML tags)."""
from __future__ import annotations

from datetime import datetime

from .models import Digest, Item, Story
from .scoring import buzz_text


def local(dt: datetime) -> datetime:
    return dt.astimezone()


def fmt_title_date(dt: datetime) -> str:
    d = local(dt)
    return f"{d.year}년 {d.month}월 {d.day}일"


def fmt_md(dt: datetime | None) -> str:
    if not dt:
        return ""
    d = local(dt)
    return f"{d.month}월 {d.day}일"


def link_text(text: str) -> str:
    """Escape characters that would break [link text]."""
    return text.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def tags_text(tags: list[str]) -> str:
    return " ".join(f"#{t}" for t in tags)


def short(text: str, limit: int = 30) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def story_links(story: Story) -> str:
    """원문 link, then each merged item (labelled by its own short title) and HN discussions."""
    links = [f"[원문]({story.primary.url})"]
    seen = {story.primary.url}
    discussions = 0
    for item in story.items:
        if item.url not in seen:
            links.append(f"[{link_text(short(item.display_title))}]({item.url})")
            seen.add(item.url)
        discussion = item.metrics.get("discussion")
        if discussion and discussion not in seen:
            discussions += 1
            label = "HN 토론" if discussions == 1 else f"HN 토론 {discussions}"
            links.append(f"[{label}]({discussion})")
            seen.add(discussion)
    for label, url in story.extra_links:
        if url not in seen:
            links.append(f"[{link_text(short(label))}]({url})")
            seen.add(url)
    return " · ".join(links)


def story_sources(story: Story) -> str:
    return " · ".join(dict.fromkeys(i.source_name for i in story.items))


def story_buzz(story: Story) -> str:
    return " · ".join(t for t in (buzz_text(i) for i in story.items) if t)


def _detailed(story: Story) -> list[str]:
    meta = [f"**{story_sources(story)}**"]
    if fmt_md(story.primary.published):
        meta.append(fmt_md(story.primary.published))
    if story.tags:
        meta.append(tags_text(story.tags))
    why = story.why_hot or story_buzz(story)
    lines = [f"### {story.rank}. {story.title}", "", " · ".join(meta), "", story.summary, ""]
    if why:
        lines.append(f"- **왜 화제인가:** {why}")
    if story.research:
        lines.append(f"- **더 알아보기:** {story.research}")
    lines += [f"- **링크:** {story_links(story)}", ""]
    return lines


def _brief(story: Story) -> list[str]:
    meta = [f"**{story_sources(story)}**"]
    if story_buzz(story):
        meta.append(story_buzz(story))
    elif fmt_md(story.primary.published):
        meta.append(fmt_md(story.primary.published))
    research = f" {story.research}" if story.research else ""
    return [
        f"### {story.rank}. {story.title}",
        "",
        f"{' · '.join(meta)} — {story.summary}{research} {story_links(story)}",
        "",
    ]


def render_markdown(d: Digest, detailed_top: int = 3) -> str:
    out = [f"# AI 다이제스트 · {fmt_title_date(d.generated_at)}", ""]
    period = f"{local(d.since):%Y.%m.%d} ~ {local(d.generated_at):%m.%d}"
    if d.stories:
        out.append(f"> {period} 동안 수집한 {d.collected}건 중 화제의 소식 {len(d.stories)}개와 기술 흐름을 정리했습니다.")
    else:
        out.append(f"> {period} 동안 새로 수집된 소식이 없습니다.")
    out.append("")

    if d.headline:
        out += [f"**이번 기간 한 줄 요약:** {d.headline}", ""]
    if not d.summarized and d.stories:
        out += ["> 참고: 요약 생성에 실패해 원문 발췌로 대신했습니다.", ""]

    if d.stories:
        out += ["## 한눈에 보기", ""]
        out += [f"{s.rank}. [{link_text(s.title)}]({s.primary.url}) — {story_sources(s)}" for s in d.stories]
        out += ["", f"## 🔥 화제의 뉴스 TOP {len(d.stories)}", ""]
        for story in d.stories:
            out += _detailed(story) if story.rank <= detailed_top else _brief(story)

    if d.trends:
        out += ["## 📈 이번 기간 기술 트렌드", ""]
        for trend in d.trends:
            related = " · ".join(f"[{link_text(i.display_title)}]({i.url})" for i in trend.items)
            out += [f"### {trend.name}", "", trend.description, "", f"관련: {related}", ""]

    out += ["---", ""]
    footer = f"수집 출처: {', '.join(d.sources_used)}" if d.sources_used else ""
    if d.failed_sources:
        failed = ", ".join(d.failed_sources)
        footer += f"{' · ' if footer else ''}수집 실패: {failed}"
    if footer:
        out += [footer, ""]
    if d.preferences_applied:
        out += [f"반영한 선호: {', '.join(d.preferences_applied)}", ""]
    if any("(사실확인불가)" in s.summary + s.why_hot + s.research for s in d.stories):
        out += ["(사실확인불가) 표시는 취재 중 원문으로 확인하지 못한 내용입니다.", ""]
    return "\n".join(out)


def fallback_story(rank: int, item: Item) -> Story:
    """Story built from a single item when the editor pass is unavailable."""
    summary = item.summary_ko or (item.text[:200] + ("…" if len(item.text) > 200 else ""))
    return Story(rank=rank, title=item.display_title, summary=summary, why_hot=buzz_text(item), items=[item], tags=item.tags)
