# AI Digest — 계획서

> v1 계획서입니다. 출력(TOP N 마크다운), 중요도 계산, 자동 실행은 [PLAN_v2.md](PLAN_v2.md)에서 개편했습니다.

매일(수동 실행) AI 업계 소식을 수집해 한국어로 요약하고, **마크다운**과 **HTML 카드뉴스**로 출력하는 Python CLI.

## 1. 확정된 요구사항

| 항목 | 결정 |
|---|---|
| 요약 엔진 | Claude Code 헤드리스 (`claude -p`, 기존 구독 사용, API 키 불필요) |
| 출력 | `output/YYYY-MM-DD.md` + `output/YYYY-MM-DD.html` (카드뉴스) |
| 실행 | 수동 실행 (`python -m ai_digest`) — 스케줄링은 추후 |
| 수집 기간 | 마지막 실행 이후 새 항목만 (첫 실행·장기 미실행 시 최대 7일) |
| 요약 | 항목별 한국어 2~3문장 + 중요도(1~5) 정렬, 상단에 "오늘의 핵심 3~5개" |
| 언어 | Python 3.12+ |

## 2. 수집 소스

우선순위 1 = 기업 공식 블로그, 2 = 개발 커뮤니티·트렌딩.

| 그룹 | 소스 | 수집 방식 |
|---|---|---|
| 1 기업 | Anthropic News | HTML 스크래핑 (공식 RSS 없음) |
| 1 기업 | OpenAI News | RSS `openai.com/news/rss.xml` |
| 1 기업 | Google AI Blog / Google DeepMind / Google Research | RSS |
| 1 기업 | NVIDIA Blog / NVIDIA Developer Blog | RSS |
| 1 기업 | Microsoft Research | RSS |
| 1 기업 | Meta | `about.fb.com/news/feed` RSS + AI 키워드 필터 (ai.meta.com은 봇 차단) |
| 1 기업 | Mistral AI | RSS `mistral.ai/rss.xml` |
| 1 기업 | Hugging Face Blog | RSS |
| 2 커뮤니티 | GitHub — 최근 생성·급상승 AI 저장소 | GitHub Search API (`topic:llm` 등, 별 수 정렬) + Trending 페이지 |
| 2 커뮤니티 | Hugging Face 트렌딩 모델·Spaces | HF API `sort=trendingScore` |
| 2 커뮤니티 | Hugging Face Daily Papers | HF API `/api/daily_papers` |
| 2 커뮤니티 | Hacker News | Algolia API, AI 키워드 + 점수 기준 |
| 2 커뮤니티 | Reddit r/MachineLearning, r/LocalLLaMA | 공식 OAuth API (app-only). 비인증 RSS/JSON은 차단되어 `REDDIT_CLIENT_ID/SECRET` 필요 |

Anthropic은 sitemap.xml의 lastmod로 후보를 고른 뒤, 각 페이지의 `article:published_time`으로 기간을 판정한다(발행일 없는 카테고리 페이지 제외). RSS 본문이 짧은 기업 글은 요약 전에 원문 페이지에서 본문 일부를 보강한다.

소스 목록은 `config/sources.yaml`에서 켜고 끄거나 추가할 수 있게 한다. 실제 URL은 개발 중 하나씩 검증한다.

## 3. 아키텍처

```
collect ──► filter(seen/기간) ──► summarize(claude -p, 일괄) ──► rank ──► render(MD, HTML)
                  ▲                                                          │
                  └────────── data/state.json (본 항목 ID, 마지막 실행 시각) ◄──┘
```

```
AI Digest/
├─ config/sources.yaml        # 소스 정의 (type, url, group, enabled, limit)
├─ ai_digest/
│  ├─ __main__.py / cli.py    # 진입점, 옵션 파싱
│  ├─ models.py               # Item 데이터클래스 (id, source, title, url, published, text, metrics)
│  ├─ collectors/             # rss, html, github, huggingface, hackernews, reddit
│  ├─ state.py                # 중복 제거·마지막 실행 기록
│  ├─ summarizer.py           # claude -p 호출, JSON 결과 파싱, 실패 시 폴백
│  └─ render/                 # markdown.py, html.py + templates/cards.html (Jinja2)
├─ data/state.json
├─ output/
└─ tests/
```

### 핵심 설계 포인트
- **수집기 독립성**: 각 수집기는 실패해도 전체를 멈추지 않는다. 실패한 소스는 리포트 하단에 표시.
- **중복 제거**: URL 정규화 해시로 ID 생성. 이미 리포트에 낸 항목은 다시 싣지 않는다.
- **요약 호출 최소화**: 항목들을 묶어 `claude -p` 1~수 회 호출(배치 25개). 도구 비활성화·JSON 전용 응답 프롬프트로 비용과 시간 절감. 결과는 `{id, title_ko, summary_ko, importance, tags}` JSON.
- **폴백**: Claude 호출 실패 시 원문 발췌로 출력 (프로그램은 항상 결과물을 남김).
- **CLI 경로**: `claude`가 PATH에 없으면 VS Code 확장 내장 바이너리를 자동 탐색, 또는 `CLAUDE_BIN` 환경변수로 지정.

### CLI 옵션
```
python -m ai_digest                 # 기본: 마지막 실행 이후
python -m ai_digest --days 3        # 기간 강제 지정
python -m ai_digest --no-summary    # 수집만 (요약 생략, 디버깅용)
python -m ai_digest --sources openai,anthropic
python -m ai_digest --dry-run       # state 갱신 안 함
```

## 4. 출력물

**Markdown**: 제목·날짜 → 오늘의 핵심 → 그룹별(기업 / 커뮤니티) 섹션, 항목마다 `제목(링크) · 출처 · 중요도 · 요약`.

**HTML 카드뉴스**: 단일 파일(외부 의존 없음), 반응형 카드 그리드, 출처 필터 버튼, 중요도 배지, 라이트/다크 모드.

## 5. 개발 단계

| 단계 | 내용 | 완료 기준 |
|---|---|---|
| 1 | 프로젝트 골격, 모델, 설정 로더, state | `--no-summary` 실행 시 빈 리포트 생성 |
| 2 | RSS 수집기 + 기업 블로그 소스 검증 | 기업 소스 대부분에서 항목 수집 |
| 3 | HTML 스크래핑(Anthropic, Meta, Mistral) | 각 소스 최신 글 추출 |
| 4 | GitHub / HF / HN / Reddit 수집기 | 커뮤니티 항목 수집 |
| 5 | Claude 요약기 (배치, JSON 파싱, 폴백) | 한국어 요약·중요도 생성 |
| 6 | Markdown / HTML 렌더러 | 결과물 확인 |
| 7 | 테스트(파서·state·렌더링), README | `pytest` 통과 |
| 추후 | Windows 작업 스케줄러 등록, 알림 연동 | — |

**진행 상황 (2026-11-30)**: 1~7단계 완료. 18개 소스 중 17개 동작(Reddit은 키 설정 시 동작), 62건 요약 약 85초, 테스트 11개 통과.

## 6. 리스크

- **스크래핑 깨짐**: 사이트 구조 변경 시 HTML 수집기가 실패할 수 있음 → 소스별 격리 + 실패 리포트.
- **Reddit 차단**: 비인증 요청이 막힐 수 있음 → RSS 우선, 실패 시 건너뜀.
- **GitHub API 제한**: 비인증 시간당 60회 → 호출 수 최소화, `GITHUB_TOKEN` 있으면 사용.
- **요약 비용/시간**: Claude 구독 사용량 소모 → 배치 호출, 중복 재요약 방지.
