# hr 실제 연동: 지금 이어진 곳과 남은 가정 (2026-11-28 코드 기준)

## 1. 계약대로 A2A로 부르는 곳
| 상대 | skill | 언제 | 실패하면 |
|---|---|---|---|
| 아카이브(`archive`) | `find_similar_decisions` | 발령 근거 후보 찾기 | `failed` / `ARCHIVE_UNAVAILABLE`·`ARCHIVE_BAD_RESPONSE`(후보를 지어내지 않는다) |
| 아카이브 | `list_cards`(`card_id`) | `record_org_change`의 근거 카드 확인(목 모드는 hr 저장소를 읽는다) | `failed` / `ARCHIVE_UNAVAILABLE`(저장하지 않는다) |
| 아카이브 | `list_cards`(최근 카드) | 직접 대화의 최근 결정(목 모드는 hr 저장소를 읽는다) | 사실에 못 읽었다고 적는다 |
| 아카이브 | `list_cards`(최근 200장) | 평가 집계·반복 확인(목 모드는 hr 저장소를 읽는다) | `failed` / `UPSTREAM_UNAVAILABLE` |
| 재무(`finance`) | `record_team_budget` | 팀 예산 확정 | 재무의 거절 이유를 그대로, 그 밖은 `FINANCE_UNAVAILABLE`·`FINANCE_BAD_RESPONSE` |
| 총괄(`orchestrator`) | `diagnose_agent_issue` | 같은 단계의 확인 필요가 반복될 때(목 모드는 보내지 않는다) | 결과에 `failed`로 남기고, 다음 판정 때 같은 조건이면 다시 보낸다 |

반대로 hr을 부르는 곳: 재무 `team_headcount`, 아카이브 `judge_step_timings`·`request_agent_diagnosis`, dashboard-api(화면 요청). 아카이브·총괄이 응답하지 않아도 이슈 시각 기록은 막지 않는다.

안전 관문은 목 모드가 아니면 템플릿 `execute()`(`clients/safety.py`의 `TemplateGate`)를 쓴다. hr 액션은 safety `registry.toml`에 등록돼 있다(`operations-guide.md` 4장). 닿지 못하면 아무것도 바꾸지 않는다(fail-closed).

## 2. 기본이 목인 연결 (`clients/real.py`)
| 환경변수 | 값 | 효과 |
|---|---|---|
| `HR_PLANNING_MODE` | `a2a` | 개발(`dev`)을 A2A로 부른다 |
| `HR_MEMORY_MODE` | `http` | memory를 REST로 부른다 (`HR_MEMORY_URL`, 없으면 `AX_MEMORY_URL`, 없으면 `http://localhost:8002`) |

`run_all.sh`는 `HR_MEMORY_URL`만 정하고 두 모드는 바꾸지 않는다.

### 진행 중인 일 (개발)
- 개발 서비스의 `list_in_progress`, `verify_handover`를 부른다. 입출력은 `contracts/.../planning.py`의 `ListInProgressInput/Output`, `VerifyHandoverInput/Output`.
- 마감은 `min(요청 마감, 지금 + 20초)`. 서비스가 꺼져 있으면 진행 중 항목 조회는 비우고 이유를 남긴다. 그 밖의 실패는 `UpstreamError` → `failed` / `UPSTREAM_UNAVAILABLE`.
- 인수인계에서만 쓰며, 인수인계는 화면에서 접었다.

### 카드 (memory)
- REST 경로와 `{"data": ...}` 봉투는 hr이 정한 가정이다: `POST /api/memory/cards`, `GET /api/memory/cards/{id}`, `GET /api/memory/cards`, `GET /api/memory/cards/search`, `PATCH .../status`, `PATCH .../candidate`.
- 지금 memory 서버에는 이 REST 경로가 없다(`shared/memory/README.md`). 그래서 `http` 모드는 쓸 수 없다.
- 근거 카드 확인과 직접 대화의 최근 결정은 이 설정과 상관없이 목 모드가 아니면 아카이브를 A2A로 부른다(`clients/archive.py`, 1장).

## 3. 오류 처리 규칙
- 다른 서비스 오류는 지어내지 않고 실패로 답한다. 메시지에는 서비스 이름 수준만 싣는다.
- 쓰기 전에 오류가 나면 상태가 바뀌지 않는다.
- 타이머(`HR_TIMER`)는 오류가 나도 멈추지 않고 감사 로그(`timer.upstream_error`)만 남긴다.

## 4. 테스트
- `domains/hr/tests/test_real_clients.py`: 가짜 memory·planning 서버(`httpx.MockTransport`)로 호출 형식, 오류 처리, fail-closed를 확인한다.
- 아카이브·재무·총괄 연결은 `test_org_rag_llm.py`·`test_org_changes.py`·`test_agent_diagnosis_request.py`에서 가짜 상대로 확인한다.
