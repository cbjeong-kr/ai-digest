# AI Digest

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Claude Code](https://img.shields.io/badge/Claude%20Code-headless-D97757)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC)
![License](https://img.shields.io/badge/license-MIT-green)

**매일 아침 AI 업계 소식을 스스로 취재해, 블로그에 바로 올릴 수 있는 한국어 다이제스트를 만드는 에이전트입니다.**

AI 기업 블로그 11곳과 개발 커뮤니티 7곳에서 지난 하루 동안의 소식을 모으고, **화제의 뉴스 TOP 10**과 **기술 트렌드**를 마크다운으로 정리합니다.
상위 뉴스는 Claude가 웹을 직접 검색해 배경과 반응을 덧붙이고, 수치를 원문과 대조합니다.

## 주요 기능

- **18개 소스 수집**: Anthropic, OpenAI, Google, NVIDIA, Meta, Mistral 등의 기업 블로그와 GitHub Trending, Hugging Face(모델·Spaces·Daily Papers), Hacker News, Reddit을 모읍니다.
- **화제성 기반 선정**: Claude가 매긴 영향도에, 커뮤니티 반응(HN 점수, GitHub 별, HF 좋아요)과 출처 가중치를 더해 순위를 정합니다. 같은 사건을 다룬 글은 하나로 묶습니다.
- **에이전트 취재와 사실 확인**: 상위 3개 뉴스는 웹 검색과 원문 읽기로 "더 알아보기"와 추가 출처를 붙입니다. 확인되지 않은 내용에는 `(사실확인불가)`를 표시합니다.
- **피드백 학습**: "고객 사례는 빼줘" 같은 자유로운 피드백을 선호 목록으로 정리해, 다음 리포트의 선정과 문체에 반영합니다.
- **완전 자동 운영**: Windows 작업 스케줄러로 매일 08:00에 실행합니다. PC가 꺼져 있었으면 다음 로그인 때 실행하고, 하루에 한 번만 돕니다. 끝나면 알림을 띄웁니다.

## 결과물 예시

실제 실행 결과에서 발췌했습니다.

```markdown
# AI 다이제스트 · 2026년 12월 1일

> 2026.11.26 ~ 12.01 동안 수집한 65건 중 화제의 소식 10개와 기술 흐름을 정리했습니다.

## 🔥 화제의 뉴스 TOP 10

### 3. Ternary Bonsai 2.5 27B, 5.9GB로 줄인 3진 모델

**HF 트렌딩 모델** · #양자화 #로컬LLM #llama.cpp

PrismML이 27B 에이전트 모델을 1.76비트, 5.93GB GGUF로 공개했다. 모델 카드에 따르면 에이전트 코딩 평균은
FP16의 약 90%(54.2 대 60.5)이고, 도구 호출은 77.2 대 77.7로 거의 같다. ...

- **왜 화제인가:** 좋아요 1,011개, 다운로드 659.3k로 로컬 LLM 커뮤니티의 관심을 모았다.
- **더 알아보기:** 모델 카드는 Qwen3.8-27B 기반이며 FP16(53.8GB) 대비 약 9배 작다고 밝힌다. ...
- **링크:** [원문](…) · [모델 카드](…)

## 📈 이번 기간 기술 트렌드

### 소형·극저비트 오픈 모델

3진 양자화, 소형 완전 공개 모델, GGUF 양자화본이 연이어 올라왔다. ...
```

## 동작 구조

```mermaid
flowchart LR
    FB[feedback.md] --> MEM[선호 정리<br/>memory/preferences.md]
    SRC[18개 소스<br/>RSS · sitemap · API] --> COL[수집 · 중복 제거]
    COL --> SUM[1차 요약<br/>한국어 제목 · 영향도]
    MEM --> SUM
    SUM --> SCORE[예비 점수<br/>영향도 · 화제성 · 출처]
    SCORE --> AGENT{{에이전트<br/>선정 · 웹 취재 · 사실 확인 · 자기 검토}}
    MEM --> AGENT
    AGENT -- 실패 시 --> EDITOR[편집장 패스<br/>도구 없이 선정]
    EDITOR -- 실패 시 --> RANK[점수 순 TOP 10]
    AGENT --> VERIFY[결과 검증<br/>id · 링크 접속 확인]
    EDITOR --> VERIFY
    RANK --> MD[블로그용 마크다운]
    VERIFY --> MD
    MD --> NOTI[Windows 알림]
```

| 단계 | 담당 | 내용 |
|---|---|---|
| 수집·점수 | Python | 결과가 늘 같아야 하는 작업. 소스별로 따로 실행하므로 한 곳이 실패해도 나머지는 계속됩니다 |
| 1차 요약 | Claude (도구 없음) | 25개씩 묶어 요약하고, JSON 스키마로 출력 형식을 강제합니다 |
| 에이전트 | Claude + WebSearch·WebFetch | TOP 10 선정, 상위 3개 취재와 사실 확인, 자기 검토 |
| 검증·출력 | Python | 에이전트 결과의 id와 개수를 확인하고, 링크가 실제로 열리는지 점검한 뒤 마크다운으로 만듭니다 |

## 설계에서 신경 쓴 점

- **판단만 에이전트에게**: 수집과 점수 계산처럼 결과가 일정해야 하는 일은 코드로 처리하고, 선정·취재·문체처럼 판단이 필요한 일만 LLM에 맡겼습니다. 덕분에 비용이 적고 결과가 안정적입니다. 실제 한 번 실행하는 데 약 2분 걸리고, 에이전트 단계의 비용 환산치는 $0.2 안팎입니다.
- **최소 권한**: 에이전트에게는 웹 읽기 도구만 줍니다. 웹 페이지에 악의적인 지시문이 섞여 있어도 에이전트가 할 수 있는 일은 결과 JSON을 쓰는 것뿐이고, 그 결과도 코드가 다시 검증합니다.
- **언제나 결과를 낸다**: 단계별로 대체합니다. 에이전트가 실패하면 편집장 패스, 그것도 실패하면 점수 순으로 리포트를 만듭니다. 시간 상한(15분)과 비용 상한을 두었고, 시간을 넘기면 프로세스 트리 전체를 종료합니다.
- **사실 우선**: 출처에 없는 수치는 쓰지 않게 하고, 확인하지 못한 내용은 지우는 대신 `(사실확인불가)`로 표시합니다. 그래서 게시자가 검토할 지점이 분명합니다.
- **사람이 고칠 수 있는 기억**: 학습한 선호는 마크다운 파일로 저장합니다. 사용자가 직접 읽고 고칠 수 있습니다.
- **운영 안정성**: 하루 한 번만 실행되도록 막아 중복 실행을 피합니다. 실패한 실행은 상태를 저장하지 않아 다음에 다시 시도합니다. 실행 중에는 유휴 절전을 막고, 7일이 지난 결과물과 로그는 자동으로 정리합니다.

## 기술 스택

- **언어**: Python 3.12+ (`httpx`, `feedparser`, `BeautifulSoup`, `PyYAML`)
- **LLM**: Claude Code 헤드리스 모드(`claude -p`). 구조화된 출력(`--json-schema`)과 도구 허용 목록을 씁니다. 별도 API 키 없이 Claude 구독으로 동작합니다.
- **운영**: Windows 작업 스케줄러, PowerShell WinRT 알림
- **테스트**: pytest (32개, 네트워크 없이 실행)

## 시작하기

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m ai_digest            # 결과: output/YYYY-MM-DD.md
```

[Claude Code](https://claude.com/claude-code)에 로그인되어 있어야 합니다. Claude Code를 켜 둘 필요는 없습니다.
`claude`가 PATH에 없으면 VS Code 확장에 들어 있는 바이너리를 자동으로 찾고, 그래도 못 찾으면 `CLAUDE_BIN` 환경변수로 경로를 지정합니다.

### 실행 옵션

```powershell
.venv\Scripts\python -m ai_digest --days 3         # 최근 3일
.venv\Scripts\python -m ai_digest --top 5          # TOP 5만
.venv\Scripts\python -m ai_digest --no-agent       # 웹 취재 없이 빠르게
.venv\Scripts\python -m ai_digest --dry-run        # 상태를 저장하지 않음 (테스트용)
.venv\Scripts\python -m ai_digest --sources openai,anthropic
.venv\Scripts\python -m ai_digest --list-sources   # 소스 목록과 가중치
```

| 옵션 | 설명 |
|---|---|
| `--notify` | 끝나면 Windows 알림을 띄웁니다. 알림을 누르면 결과 파일이 열립니다 |
| `--log` | 실행 기록을 `logs/YYYY-MM-DD.log`에도 남깁니다 |
| `--if-due HH:MM` | 가장 최근 HH:MM 이후에 이미 성공한 실행이 있으면 건너뜁니다 |
| `--no-agent` | 에이전트(웹 취재)를 건너뛰고 편집장 패스로 바로 선정합니다 |
| `--no-summary` | Claude 요약 없이 수집과 점수 계산만 합니다 |

이미 다룬 항목은 `data/state.json`에 기록되어 다음 실행에서 빠집니다.
실행할 때마다 `retention_days`(기본 7일)가 지난 결과물과 로그는 자동으로 지웁니다.

### 매일 자동 실행

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1              # 매일 08:00 + 로그인 2분 뒤
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Time 09:30  # 시각 변경
Start-ScheduledTask -TaskName 'AI Digest'                                       # 지금 바로 실행
powershell -ExecutionPolicy Bypass -File scripts\unregister_task.ps1            # 해제
```

- 하루에 한 번만 실행됩니다. 08:00에 PC가 꺼져 있었으면 다음 로그인 때 실행되고, 실패하거나 중간에 끊긴 실행은 다음 기회에 다시 시도합니다.
- 로그인한 상태이고 네트워크에 연결되어 있을 때만 실행됩니다. 콘솔 창 없이 돌고, 30분이 넘으면 종료됩니다.

### 피드백

첫 실행 때 만들어지는 `feedback.md`에서 `---` 아래에 자유롭게 적으면 됩니다.

```markdown
- 고객 사례 글은 빼줘
- 로컬 LLM, 양자화 소식은 더 챙겨줘
```

다음 실행 때 이 내용이 `memory/preferences.md`(더 보고 싶은 것, 빼고 싶은 것, 문체)로 정리되고, 리포트 하단에 "반영한 선호"로 표시됩니다.
두 파일 모두 개인 취향이 담기므로 `.gitignore`에 포함해 저장소에는 올리지 않습니다.

## 설정 (`config/sources.yaml`)

| 설정 | 기본값 | 설명 |
|---|---|---|
| `top_n` / `detailed_top` | 10 / 3 | 화제 뉴스 개수 / 자세히 쓰는 순위 |
| `trend_count` | 5 | 기술 트렌드 최대 개수 |
| `candidate_pool` | 40 | 에이전트에 넘기는 후보 수 |
| `score_weights` | 0.5 / 0.3 / 0.2 | 영향도 / 화제성 / 출처 가중치 비중 |
| `agent.research_top` | 3 | 심층 취재할 상위 뉴스 수 |
| `agent.time_limit_min` / `agent.max_budget_usd` | 15 / 5 | 에이전트 시간·비용 상한 |
| `retention_days` | 7 | 결과물·로그 보관 기간 (0이면 자동 삭제 안 함) |
| 소스별 `weight`, `limit`, `keywords`, `enabled` | — | 출처 가중치, 최대 항목 수, AI 키워드 필터, 사용 여부 |

| 환경변수 | 용도 |
|---|---|
| `CLAUDE_BIN` | claude 실행 파일 경로 |
| `GITHUB_TOKEN` | GitHub API 사용 한도를 늘립니다 (선택) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` | Reddit 수집에 필요합니다. [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps)에서 유형 **script**로 앱을 만들어 받습니다. 없으면 Reddit만 건너뜁니다 |

## 프로젝트 구조

```
ai_digest/
├─ collectors/      # rss, sitemap, github, huggingface, hackernews, reddit
├─ summarizer.py    # claude -p 호출, 1차 요약, 편집장 패스
├─ agent.py         # 에이전트 단계 (웹 취재 · 사실 확인 · 결과 검증)
├─ scoring.py       # 화제성 · 예비 점수
├─ memory.py        # 피드백 → 선호 기억
├─ pipeline.py      # 전체 흐름과 단계별 대체
├─ render.py        # 블로그용 마크다운
├─ notify.py        # Windows 알림
└─ cli.py           # 진입점, 하루 1회 실행 · 보관 기간 관리
config/sources.yaml # 소스와 설정
scripts/            # 작업 스케줄러 등록/해제
tests/              # pytest
```

## 개발 기록

이 프로젝트는 계획서를 쓰고 검토한 뒤 구현하는 방식으로 세 번에 걸쳐 발전했습니다.

| 버전 | 계획서 | 내용 |
|---|---|---|
| v1 | [PLAN.md](PLAN.md) | 수집기 18종, 한국어 요약, HTML 카드뉴스 |
| v2 | [PLAN_v2.md](PLAN_v2.md) | 화제성 점수, TOP 10과 트렌드, 블로그용 마크다운, 자동 실행 |
| v3 | [PLAN_v3.md](PLAN_v3.md) | 에이전트(웹 취재·사실 확인·자기 검토), 피드백 학습 |

## 라이선스

[MIT](LICENSE)
