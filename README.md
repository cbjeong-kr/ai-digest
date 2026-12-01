# AI Digest

AI 업계 소식을 모아 **화제의 뉴스 TOP 10**과 **이번 기간 기술 트렌드**를 블로그에 바로 붙여 넣을 수 있는 마크다운으로 정리하는 에이전트입니다.
설계 문서: [PLAN.md](PLAN.md) (v1), [PLAN_v2.md](PLAN_v2.md) (v2: TOP N·마크다운·자동 실행), [PLAN_v3.md](PLAN_v3.md) (v3: 에이전트·피드백)

## 동작 방식

1. **피드백 반영**: `feedback.md`에 새로 적힌 내용이 있으면 `memory/preferences.md`에 정리해 기억합니다.
2. **수집**: 기업 블로그 11곳과 개발 커뮤니티(GitHub, Hugging Face, Hacker News, Reddit)에서 마지막 실행 이후의 새 소식을 모읍니다.
3. **1차 요약**: Claude가 항목마다 한국어 제목, 한 문장 요약, 영향도(1~5점)를 매깁니다. 이때 선호를 반영합니다.
4. **예비 점수**: `0.5 × 영향도 + 0.3 × 화제성 + 0.2 × 출처 가중치`로 계산해 후보 40개를 고릅니다. 화제성은 HN 점수, GitHub 별, HF 좋아요 같은 반응 수치를 로그 스케일로 환산한 값입니다.
5. **에이전트**: Claude가 웹 검색과 웹 읽기 도구로 다음 일을 직접 합니다. 보통 1~2분 걸리고, 최대 15분으로 제한합니다.
   - 같은 사건을 다룬 글을 하나로 묶고 TOP 10과 기술 트렌드를 정합니다.
   - 상위 3개는 원문과 다른 보도, 개발자 반응을 찾아 **"더 알아보기"**와 추가 링크를 붙입니다.
   - 수치와 주장을 출처와 대조합니다. 확인하지 못한 내용에는 **"(사실확인불가)"**를 붙입니다.
   - 초안을 체크리스트로 스스로 점검합니다. 점검 내용은 로그에 남습니다.
6. **출력**: `output/YYYY-MM-DD.md`에 저장합니다. 같은 날 다시 실행하면 파일 이름에 `_HHMM`이 붙습니다.

에이전트에게는 웹 읽기 도구만 주고, 파일 쓰기나 명령 실행 권한은 주지 않습니다. 에이전트가 가져온 링크는 프로그램이 실제로 열리는지 확인한 뒤 싣습니다.
**실패하면 단계별로 대체합니다.** 에이전트가 실패하면 웹 조사 없이 편집장 패스로 선정하고, 그것도 실패하면 예비 점수 순으로 뽑습니다. 어떤 경우에도 결과 파일은 만들어지고, 대체된 경우에는 알림 제목에 "(심층 취재 없이)" 같은 표시가 붙습니다.

## 피드백 주기

프로젝트 폴더의 [feedback.md](feedback.md)에서 `---` 아래에 아무 때나 자유롭게 적으면 됩니다.

```markdown
- 고객 사례 글은 빼줘
- 로컬 LLM, 양자화 소식은 더 챙겨줘
- 문장을 더 짧게
```

- 다음 실행 때 Claude가 이 내용을 `memory/preferences.md`(더 보고 싶은 것, 빼고 싶은 것, 문체)로 정리하고, `feedback.md`는 비웁니다. 원문은 `memory/feedback_log.md`에 보관됩니다.
- 정리된 선호는 1차 요약의 영향도와 에이전트의 선정·문체에 반영되고, 리포트 맨 아래에 **"반영한 선호"**로 표시됩니다.
- `preferences.md`는 직접 고치거나 지워도 됩니다. 매 실행마다 다시 읽습니다.

## 설치

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

요약에는 Claude Code CLI(`claude`)를 씁니다. Claude Code에 한 번 로그인해 두면 되고, VS Code나 Claude Code를 켜 둘 필요는 없습니다.
PATH에 `claude`가 없으면 VS Code 확장에 들어 있는 바이너리를 자동으로 찾습니다. 그래도 못 찾으면 `CLAUDE_BIN` 환경변수로 경로를 지정하세요.

## 실행

```powershell
.venv\Scripts\python -m ai_digest                  # 마지막 실행 이후 (첫 실행은 최근 1일)
.venv\Scripts\python -m ai_digest --days 3         # 최근 3일
.venv\Scripts\python -m ai_digest --top 5          # TOP 5만
.venv\Scripts\python -m ai_digest --dry-run        # state.json을 갱신하지 않음 (테스트용)
.venv\Scripts\python -m ai_digest --sources openai,anthropic
.venv\Scripts\python -m ai_digest --list-sources   # 소스 목록과 가중치 확인
```

| 옵션 | 설명 |
|---|---|
| `--notify` | 끝나면 Windows 알림을 띄웁니다. 알림을 누르면 결과 파일이 열립니다 |
| `--log` | 실행 기록을 `logs/YYYY-MM-DD.log`에도 남깁니다 |

실행할 때마다 `retention_days`(기본 7일)가 지난 결과물(`output/*.md`)과 로그(`logs/*.log`)를 자동으로 지웁니다. 블로그에 올릴 결과물은 7일 안에 다른 곳에 옮겨 두세요.
| `--no-agent` | 에이전트(웹 취재)를 건너뛰고 편집장 패스로 바로 선정합니다 (더 빠름) |
| `--no-summary` | Claude 요약 없이 수집과 점수 계산만 합니다 |

이미 다룬 항목은 `data/state.json`에 기록되어 다음 실행에서 빠집니다. TOP 10에 들지 않은 항목도 마찬가지입니다.
1차 요약이 전부 실패하면 상태를 갱신하지 않으므로, 다음 실행에서 같은 항목을 다시 시도합니다.

## 매일 자동 실행 (Windows 작업 스케줄러)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1              # 매일 08:00
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Time 09:30  # 시각 변경 (다시 실행하면 덮어씀)
Start-ScheduledTask -TaskName 'AI Digest'                                       # 지금 바로 실행
powershell -ExecutionPolicy Bypass -File scripts\unregister_task.ps1            # 해제
```

- **언제 실행되나요**: 매일 08:00과, **로그인하고 2분 뒤**에 실행됩니다. 다만 하루에 한 번만 돕니다. 가장 최근 08:00 이후에 이미 성공한 실행이 있으면 건너뜁니다(`--if-due`).
  - 08:00에 PC가 꺼져 있었다면, 그다음 처음 켜고 로그인할 때 실행됩니다.
  - 그날 다시 켜면 건너뜁니다. 건너뛴 기록은 로그에 한 줄로 남습니다.
  - 실행이 실패하거나 중간에 끊기면 다음 로그인이나 08:00에 다시 시도합니다.
  - 며칠 꺼져 있었다면 최대 7일치를 한 번에 정리합니다.
- **실행 조건**: 로그인한 상태이고 네트워크에 연결되어 있을 때만 실행합니다. 콘솔 창은 뜨지 않고, 30분이 넘으면 강제로 종료합니다.
- **로그인 없이 실행하고 싶다면**: Windows 자동 로그인을 설정하면 PC를 켜기만 해도 실행됩니다. 다만 전원만 켜면 누구나 이 PC에 들어올 수 있게 된다는 점에 주의하세요.
- **결과 확인**: 알림을 누르거나 `output/` 폴더를 열면 됩니다. 실패했을 때는 `logs/`에서 원인을 확인할 수 있습니다.

## 설정 (`config/sources.yaml`)

| 설정 | 기본값 | 설명 |
|---|---|---|
| `top_n` | 10 | 화제 뉴스 개수 |
| `detailed_top` | 3 | 이 순위까지는 3줄 요약, 화제 이유, 링크를 모두 넣고, 그 아래는 한 문단으로 씁니다 |
| `trend_count` | 5 | 기술 트렌드 최대 개수 |
| `candidate_pool` | 40 | 편집장 패스에 넘기는 후보 수 |
| `score_weights` | 0.5 / 0.3 / 0.2 | 영향도 / 화제성 / 출처 가중치 비중 |
| `agent.enabled` | true | 에이전트 단계 사용 여부 |
| `agent.research_top` | 3 | 심층 취재할 상위 뉴스 수 |
| `agent.time_limit_min` | 15 | 에이전트 제한 시간(분). 넘으면 편집장 패스로 대체합니다 |
| `agent.max_budget_usd` | 5 | 에이전트 1회 실행의 비용 상한 |
| 소스별 `weight` | 기업 0.7, 커뮤니티 0.6 | Anthropic, OpenAI, Google AI, DeepMind는 1.0 |

소스는 `enabled: false`로 끄거나, `limit`, `keywords`를 조정할 수 있습니다.

| 그룹 | 소스 |
|---|---|
| 기업 | Anthropic, OpenAI, Google AI Blog, Google DeepMind, Google Research, NVIDIA Blog, NVIDIA Developer, Microsoft Research, Meta, Mistral AI, Hugging Face Blog |
| 커뮤니티 | GitHub Trending, GitHub 신규 AI 저장소, HF 트렌딩 모델·Spaces, HF Daily Papers, Hacker News, Reddit |

### 선택 환경변수

| 변수 | 용도 |
|---|---|
| `CLAUDE_BIN` | claude 실행 파일 경로 |
| `GITHUB_TOKEN` | GitHub API 사용 한도를 늘립니다 (없어도 동작) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` | Reddit 수집에 **필요**합니다. Reddit은 로그인하지 않은 접근을 막습니다 |

**Reddit 키 발급 방법**
1. <https://www.reddit.com/prefs/apps>에서 "create another app"을 누릅니다.
2. 유형은 **script**를 고르고, redirect uri에 `http://localhost:8080`을 입력합니다.
3. 앱 이름 아래에 표시되는 문자열(ID)과 secret을 위 두 환경변수로 설정합니다.

이때 환경변수는 **사용자 환경변수**로 등록해야 작업 스케줄러 실행에도 적용됩니다.
키를 설정하지 않으면 Reddit만 "수집 실패"로 표시되고, 나머지는 정상 동작합니다.

## 테스트

```powershell
.venv\Scripts\python -m pytest
```
