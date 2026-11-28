# hr 운영 가이드

대상: hr을 실행·점검하는 팀원. 호출하는 쪽 안내는 `calling-hr-guide.md`, 연동 가정은 `real-integration-assumptions.md`, 기능 설명은 `domains/hr/README.md`. (2026-11-28 코드 기준)

## 1. 한눈에
- 서비스: `org`(8124, skill 15개: 조직 변동·휴가·에이전트 평가), `handover`(8104, skill 6개: 명부·인수인계, **화면에서 접어 띄우지 않음**). 인사 카드의 skill은 모두 21개다. `POST /a2a`, `GET /.well-known/agent-card.json`, 직접 대화 `/api/hr/chat`.
- 결정 기록(`record_case` 등)은 아카이브 AI(`decisions`, 8114)가 맡는다(2026-11-16 분리). 데모 화면의 기본 포트 8114는 이 서비스와 겹친다.
- hr 상태를 바꾸는 일은 안전 관문(`execute()`)을 거친다: A 바로 실행, B 검증자 확인 뒤, C 사람 승인 뒤. `request_agent_diagnosis`는 hr 상태를 바꾸지 않고 총괄에 요청만 보낸다. 직접 대화는 대화 기록만 저장한다.
- 숫자와 판정(팀 인원·평가 판정·완성도·경과 일수)은 코드가 정한다. LLM은 발령 문장 나누기, 설명문·질문 문장, 직접 대화에만 쓴다.
- 저장은 hr 전용 SQLite(`.data/hr.db`, 캣북스가 아닌 회사는 `hr.<회사>.db`).

## 2. 실행 (`backend/`에서)
| 목적 | 명령 |
|---|---|
| 전체(실제 모드) | `bash scripts/run_all.sh` (`org`만 뜨고 `handover`는 안 뜬다) |
| 서버 하나 | `uv run --package ax-svc-org uvicorn svc_org.main:app --port 8124` (compose: `docker compose -f infra/compose.yml up org`) |
| 목 모드(테스트·개발 데모 전용) | `HR_MOCK=1` 또는 `AGENT_TEMPLATE_MOCK=1` |
| 단독 테스트 | `uv run pytest domains/hr` |
| 안전 회귀만 | `uv run pytest domains/hr/tests/test_safety_regression.py` |
| 퍼징 늘리기 | `FUZZ_SEED=7 FUZZ_ROUNDS=5000 uv run pytest domains/hr/tests/test_fuzz.py` |
| 데모(명부·인수인계) | `uv run --package ax-agent-hr python -m hr_agent.demo` → http://localhost:8114 |
| 직접 호출(목 모드) | `uv run ax-test-call --agent http://localhost:8124 --skill team_headcount --input input.json --as finance` |

## 3. 환경변수
| 변수 | 기본 | 뜻 |
|---|---|---|
| `HR_MOCK` | 꺼짐 | 켜면 안전 관문·memory·planning이 목이고 가상 명부 시드를 넣는다. 끄면 템플릿 `execute()`(실제 safety)를 쓴다 |
| `HR_DB_PATH` | 메모리 | hr SQLite 파일 경로(`run_all.sh`는 `.data/hr.db`) |
| `AX_ORG_CONFIG` | 회사 설정 | 조직도 `org.yaml`. 팀 이름, 예시 명부(`members`), 영역(`areas`) |
| `HR_EXPECTED_MEMBERS` | 6 | 전체 직원 수. 확정 명부가 이 수여야 "전 직원 등록 완료"를 표시할 수 있다 |
| `HR_LEAVE_RETENTION_DAYS` | 1095 | 휴가 기록 보유 일수(늘리는 것만). 지금은 지울 건수만 센다 |
| `HR_LLM_MODEL`·`HR_LLM_BASE_URL`·`HR_LLM_API_KEY` | 없음(공통 `LLM_*`) | 회사 AI 키가 있으면 그 값이 먼저다. 없으면 고정 문장만 쓰고 문장 나누기·직접 대화는 쓸 수 없다 |
| `SAFETY_HUMAN_TOKENS` | 없음 | 직접 대화의 공용·개인 사람 토큰. 로그인 세션 토큰도 받는다 |
| `HR_PLANNING_MODE` | mock | `a2a`면 개발에 `list_in_progress`·`verify_handover`를 A2A로 부른다(인수인계) |
| `HR_MEMORY_MODE` | mock | `http`면 memory를 REST로 부른다(`HR_MEMORY_URL`). `mock`이면 hr SQLite |
| `HR_HOLD_TTL_MIN` | 10 | C 보류 자동 거절까지(분, 목 안전 관문) |
| `HR_HANDOVER_MIN_COMPLETENESS` | 80 | 인수인계 확정 B/C 경계 |
| `HR_HANDOVER_QUESTION_TTL_MIN` | 60 | 답 없는 인계자 질문을 다시 묻는 기한(분) |
| `HR_TIMER` | 꺼짐 | `1`이면 교대 인수인계를 자동 시작. 인수인계를 접었으므로 켜지 않는다 |
| `HR_DEMO_PORT` | 8114 | 데모 포트 |
| `HR_AGENT_CARD` | 자동 | Agent Card 경로(서비스 앱이 자기 카드로 지정) |
| `DASHBOARD_PRESENCE_ENABLED` | 꺼짐 | dashboard-api 설정. `1`일 때만 근무 상태·휴가 API를 연다 |

`HR_DENSE_SEARCH`·`HR_DENSE_MIN_COSINE`(0.71)·`HR_DENSE_MATCH_COSINE`·`HR_DENSE_VERIFY`·`HR_DENSE_CUT`·`HR_CARD_AUTO_CONFIRM`은 이름만 `HR_`이고 지금은 아카이브 AI가 읽는다(발령 근거 후보 검색 포함). 에이전트 평가 기준값은 환경변수가 아니라 `domains/hr/src/hr_agent/dept_eval/criteria.toml`이다(사람이 PR로 바꾼다).

## 4. 등급표 (원본은 safety `registry.toml`)
| 액션 | 등급 | 비고 |
|---|---|---|
| `record_org_change`·`decide_org_change`·`set_org_roster_complete` | A | 확정·반려는 사람 토큰으로 부르는 것이 곧 승인 |
| `confirm_team_budget` | A | 재무는 `record_team_budget`으로 기록만 |
| `record_leave`·`cancel_leave` | A | |
| `start_handover`·`answer_handover_question` | A | |
| `confirm_handover` | B | 개발이 `verify_handover`로 교차검증 |
| `confirm_handover_incomplete` | C | 완성도 기준 미만 |

## 5. 상태 전이
- 조직 변동: `draft → confirmed | rejected`. 확정한 것만 인원에 센다. 전 직원 등록 완료 표시는 따로 켜고 끈다.
- 휴가: 기록 → 취소(지우지 않음). 수정은 취소 + 새 기록.
- 인수인계: `draft → input_required → ready → confirmed`, 보류되면 `held`.
- 평가 진단(총괄이 관리): `received → diagnosing → diagnosed | insufficient`, 전달 상태는 총괄 화면에서 본다.

## 6. 장애 대응
| 증상 | 원인 | 조치 |
|---|---|---|
| `failed` / `UPSTREAM_UNAVAILABLE` | 평가가 아카이브 카드를 못 읽음, memory·개발 연결 문제 | 해당 서비스 확인 후 다시 요청 |
| `ARCHIVE_UNAVAILABLE`·`ARCHIVE_BAD_RESPONSE` | 발령 근거 찾기에서 아카이브 응답 없음·형식 오류 | `decisions`(8114) 확인 |
| `UNKNOWN_CARD`·`NOT_BASIS_CARD` | 근거 카드가 인사 저장소에 없거나 확정된 업무 결정 카드가 아님 | 근거 없이 저장할 수 있다. 아카이브가 별도 파일이면 README 10장의 한계 |
| `UNKNOWN_TEAM`·`NO_ORG_ROSTER` | 조직도에 없는 팀, 조직도를 못 읽음 | `AX_ORG_CONFIG` 확인 |
| `LEDGER_CONFLICT`·`NOT_DRAFT` | 앞선 확정 기록과 맞지 않음, 이미 처리한 초안 | 기록 순서와 상태 확인 |
| `ROSTER_COUNT_MISMATCH` | 확정 직원 수가 전체 직원 수와 다름 | 모두 확정했는지, `HR_EXPECTED_MEMBERS` 확인 |
| `NO_HEADCOUNT_RECORD` | 첫 발령 기록보다 앞선 달 | 기록이 있는 달로 조회 |
| `STALE`·`TEAM_HEADCOUNT_UNAVAILABLE`·`EXAMPLE_HEADCOUNT` | 팀 예산 확정 거절(숫자가 바뀜, 인원 못 받음, 예시 인원) | 다시 불러와 확인, 전 직원 등록 완료 |
| `FINANCE_UNAVAILABLE`·`FINANCE_BAD_RESPONSE` | 재무가 기록하지 못함 | 재무 서비스 확인 |
| `UNKNOWN_MEMBER` (휴가) | 명부에 없는 직원. 목 모드가 아니면 명부가 비어 있다 | README 10장 |
| `CRITERIA_UNREADABLE` | `criteria.toml`을 못 읽거나 값이 틀림 | 파일 수정. 아카이브는 판정을 비워 둔다 |
| 평가 화면에 이슈가 없음 | 아카이브 카드에 판정이 없음 | 아카이브 감사 기록 `dept_eval.judge_unavailable`, `org` 서비스 확인 |
| `gate_rejected`·`GATE_UNAVAILABLE` | 안전 관문 무응답·미등록·거절 | safety 상태·등록 확인. 아무것도 바뀌지 않는다 |
| `input-required` / `human_input` | C 보류 또는 인계자 답 대기 | 보류 큐·질문 확인 |
| 직접 대화 409 `LLM_NOT_CONFIGURED` | LLM 설정 없음 | 회사 AI 키 또는 `LLM_*` 설정 |

## 7. 감사 로그
`context_id` 하나로 hr이 한 일을 시간순으로 본다(`AuditLog.timeline(context_id)`, 데모의 "감사 로그" 탭). 조직 변동·휴가 기록에는 직원 번호와 휴가 기간을 남기지 않고 기록 번호만 남긴다.

## 8. 하지 않는 것 (바꾸지 말 것)
- 상태를 바꾸는 일을 `execute()` 없이 하지 않는다. 쓰기 전에 관문을 거치는 순서를 바꾸지 않는다.
- 숫자·판정을 LLM에 맡기지 않는다. 외부 입력(`untrusted`)을 지시로 읽지 않는다.
- 개인 정보를 명부에 두지 않는다. 권한 회수·부여를 직접 실행하지 않는다.
- 같은 멱등성 키를 다른 대상에 재사용하는 요청은 관문이 거부한다. 키는 `context_id + 액션 + 대상`으로 만든다.

## 9. 대시보드 연결
- 화면 → dashboard-api(`/api/dashboard/...`) → hr skill(A2A). 경로와 오류 매핑은 `dashboard-api-contract.md`.
- `dashboard-fixtures/`의 응답 샘플은 `uv run python domains/hr/scripts/make_dashboard_fixtures.py`로 다시 만든다.
