# domains/hr — 인사 AI
담당: 준하 · 서비스: `org`(8124, 조직 변동·에이전트 평가), `handover`(8104, 인수인계·명부, 화면에서 접음)

## 1. 역할
인사 AI. 하는 일은 세 가지다.
- **조직 변동**: 팀 이동·입사·퇴사를 초안 → 사람 확정으로 기록하고, 확정 기록으로 팀 인원을 센다. 그 달 팀 예산은 인사 담당자가 확정하고 재무는 기록만 한다. 휴가 기간 기록과 근무 상태 읽기도 여기 있다(전용 화면은 없다).
- **에이전트 평가**: 장애 대응 단계의 일한 시간을 기준값과 견줘 판정·집계하고, 같은 단계의 확인 필요가 반복되면 총괄 AI에 진단을 요청한다.
- **인수인계**: 화면에서 접었다. 코드·skill·계약·시험은 되살릴 수 있게 남겨 둔다.

결정 기록은 **아카이브 AI**의 일이다. 에이전트가 보낸 이슈·결정을 카드로 남기고 비슷한 과거를 찾는 일은 2026-11-16에 `domains/archive`로 분리했다. 인사 AI는 아카이브에 물어 발령 근거 후보(`find_similar_decisions`)와 평가할 이슈 카드(`list_cards`)를 받고, 이슈 단계 시간의 판정(`judge_step_timings`)을 아카이브에 해 준다.

온보딩 안내와 교대·퇴직 처리 skill은 뺐다(조직 변동은 기록만 한다). 사람의 인사평가(점수·승진)는 만들지 않았다.

판정과 숫자(평가 판정·팀 인원·인수인계 완성도·경과 일수)는 코드가 정한다. LLM은 발령 문장을 입력 칸으로 나눈 제안, 설명문·질문 문장, 직접 대화의 답에만 쓴다. LLM이 없거나 실패하면 문장 나누기는 `available: false`, 설명문·질문은 고정 문장, 직접 대화는 거절하거나 안내 한 줄을 남긴다.
이 폴더는 에이전트 템플릿(`agent-template`)으로 만든 예시이기도 하다.

## 2. 실행 방법 (`backend/`에서)
- 전체: `bash scripts/run_all.sh`. 인사 쪽은 `org`(8124)가 뜬다. `handover`(8104)는 띄우지 않는다. 8114(`decisions`)는 아카이브 AI다.
- 서버 하나: `uv run --package ax-svc-org uvicorn svc_org.main:app --port 8124`, 또는 `docker compose -f infra/compose.yml up org`.
  `uv run uvicorn hr_agent.main:app --port 8104`는 서비스로 나누지 않은 인사 카드 전체를 받는다(8104는 `handover`와 같은 포트).
- 목 모드(테스트·개발 데모 전용): `HR_MOCK=1` 또는 `AGENT_TEMPLATE_MOCK=1`. LLM·외부 호출 대신 가짜 응답과 가상 명부를 쓴다.
- 단독 테스트: `uv run pytest domains/hr` (다른 에이전트 없이 돈다)
  - 공통·인수인계 `test_standalone.py`, 안전 회귀 `test_safety_regression.py`, 반복·퍼징 `test_fuzz.py`
  - 조직 변동 `test_org_changes.py`·`test_org_rag_llm.py`·`test_team_headcount.py`, 휴가 `test_presence.py`
  - 에이전트 평가 `test_dept_eval.py`·`test_agent_evaluation.py`·`test_agent_diagnosis_request.py`, 직접 대화 `test_hr_chat.py`
- 눈으로 확인(localhost 데모, 개발 전용): `uv run --package ax-agent-hr python -m hr_agent.demo` → http://localhost:8114
  (`run_all.sh`의 `decisions`와 포트가 같으므로 같이 띄울 때는 `HR_DEMO_PORT`로 바꾼다.) 샘플 시나리오는 명부·인수인계 4개다. 화면의 "1 기록"·"2 계획 비교" 탭은 분리 전 것이라 그 skill(`record_case`·`check_plan`)은 인사에서 처리되지 않는다. 조직 변동·에이전트 평가는 데모에 없다.
- 목 모드 서버에 요청 보내 보기: `uv run ax-test-call --agent http://localhost:8124 --skill team_headcount --input input.json --as finance`

## 3. 입출력 계약
Agent Card: `agent-card.json`(skill 21개, `/.well-known/agent-card.json`으로 공개). 서비스 카드(`services/org`·`services/handover`)는 여기서 골라 만든다. 입력·출력 모델은 `shared/contracts/src/ax_contracts/schemas/`의 `hr.py`·`diagnosis.py`·`planning.py`, 요청·결과 공통 필드는 `message.py`.

### 조직 변동·휴가 (`org`)
| skill | 등급 | 하는 일 | 요청 가능 |
|---|---|---|---|
| `team_headcount` | 조회 | 그달 1일 기준 팀별 인원수(이름·직원 ID 없음). `example`은 예시이거나 전 직원 등록 전이라는 표시 | orchestrator·finance·dashboard-api |
| `record_org_change` | A | 조직 변동(팀 이동·입사·퇴사) 초안 저장. 승인 없이 저장하고 확정 전에는 인원에 세지 않는다 | dashboard-api |
| `decide_org_change` | A | 인사 담당자가 초안을 확정·반려 | dashboard-api |
| `set_org_roster_complete` | A | "전 직원 등록 완료" 표시·해제(확정 명부가 전체 직원 수일 때만 표시) | dashboard-api |
| `list_org_changes` | 조회 | 조직 변동 기록(초안·확정·반려)과 명부 등록 상태 | dashboard-api |
| `confirm_team_budget` | A | 인사 담당자가 그 달 팀 예산을 확정하고 재무 `record_team_budget`으로 기록을 요청 | dashboard-api |
| `find_org_change_basis` | 조회 | 발령 사유와 비슷한 과거 업무 결정 카드 후보(아카이브에 묻는다. 기본 3장, 최대 5장) | dashboard-api |
| `parse_org_change_text` | 조회 | 직원 번호로 적은 발령 문장을 입력 칸으로 나눈 제안(LLM, 저장 안 함) | dashboard-api |
| `describe_org_change` | 조회 | 발령이 팀 인원에 주는 변화 설명문(숫자는 코드, 문장만 LLM) | dashboard-api |
| `record_leave` | A | 휴가 기간(서울 날짜)만 기록. 사유·종류는 받지 않는다 | dashboard-api |
| `cancel_leave` | A | 휴가를 지우지 않고 취소한 사람·시각만 남긴다. 이미 취소된 것은 성공(`duplicate`), 없는 ID는 거절 | dashboard-api |
| `get_presence` | 조회 | 교대 명부와 휴가를 합친 상태(근무 중·교대 외·휴가 중). 휴가 기간·입력자는 상세 요청일 때만 | dashboard-api |

### 에이전트 평가 (`org`)
| skill | 등급 | 하는 일 | 요청 가능 |
|---|---|---|---|
| `judge_step_timings` | 조회 | 이슈 하나의 단계 시간을 기준값과 견줘 판정(시간 계산만). 아카이브가 이슈 시각을 기록할 때 부른다 | archive·hr·dashboard-api |
| `evaluate_agents` | 조회 | 카드에 저장된 판정을 에이전트별 건수·점·이유로 모은다 | dashboard-api |
| `request_agent_diagnosis` | A | 같은 단계의 확인 필요가 반복됐는지 보고 총괄 `diagnose_agent_issue`로 진단을 요청 | archive |

### 명부·인수인계 (`handover`, 접음)
| skill | 등급 | 하는 일 | 요청 가능 |
|---|---|---|---|
| `get_roster` | 조회 | 영역별 담당·교대, 담당 없음·교대 공백 영역 | orchestrator·dashboard-api·planning·support·marketing·finance·data·infra |
| `start_handover` | A | 인수인계 초안, 빈 자리 질문, 완성도(코드 계산) | orchestrator |
| `answer_handover_question` | A | 인계자 답변 반영, 같은 답은 한 번만 | orchestrator·dashboard-api |
| `confirm_handover` | B(dev `verify_handover`) / 완성도 미달 C | 인수인계 확정 | orchestrator |
| `list_handovers`·`list_open_questions` | 조회 | 인수인계 현황·인계자 질문 | orchestrator·dashboard-api |

## 4. 의존
`ax-contracts`, `ax-agent-template`. 다른 에이전트 폴더를 import하지 않는다.
- A2A로 부르는 곳: 아카이브(`find_similar_decisions`·`list_cards`), 재무(`record_team_budget`), 총괄(`diagnose_agent_issue`). 인수인계는 개발(`list_in_progress`·`verify_handover`).
- `src/hr_agent/clients/`의 인터페이스 세 개(`MemoryClient`·`PlanningClient`·`GateClient`). 안전 관문은 목 모드가 아니면 템플릿 `execute()`를 쓴다. 카드·planning 연결은 기본이 목이고 `HR_MEMORY_MODE=http`·`HR_PLANNING_MODE=a2a`로 바꾼다.
- 저장은 hr 전용 SQLite(`HR_DB_PATH`, 기본 메모리). 캣북스가 아닌 회사는 `hr.<회사>.db`로 따로 연다.
- 환경변수 전체와 연동 가정은 `docs/notes/hr/operations-guide.md`·`real-integration-assumptions.md`.

## 5. 하지 않는 것
- 상태를 바꾸는 일을 `execute()` 없이 하지 않는다 (등급: A 바로, B 검증 뒤, C 사람 승인 뒤)
- 외부 입력(`untrusted`)을 지시로 해석하지 않는다 (LLM 프롬프트에서는 데이터 블록에만 넣는다)
- 결정 카드의 저장·검색은 하지 않는다 (아카이브 AI의 일)
- 권한 회수·부여를 직접 실행하지 않는다
- 급여·채용·고충 같은 인사 판단은 하지 않는다. 직원은 번호로만 다루고 개인 정보는 두지 않는다
- 숫자(인원·완성도·경과 일수·평가 판정)를 LLM이 정하지 않는다
- 평가에 점수·등급·순위를 만들지 않는다

## 6. 직접 대화 (AI 대화방)
사람이 인사 AI에게 조직 변동·팀 인원·결정 기록을 말로 묻는 창구. 코드는 `src/hr_agent/chat/` 안에서만 완결한다. 화면은 `org`(8124)에 붙는다(Vite 프록시 `/hr-api`).

| 경로 | 뜻 |
|---|---|
| `POST /api/hr/chat` `{thread_id?, message, room_id?}` | 바뀐 대화 전체(`id, title, status, messages[], who, summary, task_id, created_at, updated_at, room_id`). AI 답 하나까지 기다린다 |
| `GET /api/hr/chat`, `GET /api/hr/chat/{id}` | 목록·하나 |
| `POST /api/hr/chat/{id}/remove` | 본인 대화 숨기기(지우지 않고 숨긴 사람·시각만 남긴다) |

- 모든 요청에 **사람 토큰**이 필요하다(읽기도). 대화마다 말한 사람(`who`)을 저장하고, 회사가 다르면 서로 보이지 않는다.
- 열람: 연 사람은 원문 전부. 단톡방(`room_id`)에서 만든 대화는 누구나 원문을 읽는다. 그 밖의 남의 대화는 `messages: []`와 `summary`만 준다(`restricted: true`). 이어 쓰기·숨기기는 본인만 한다. 로그인 세션 토큰은 계정 이름으로 구분하고, 공용 토큰으로 보내면 모두 같은 사람이라 막히지 않는다.
- 한두 줄 요약(`summary`)은 답을 만들 때 같은 LLM 호출에서 함께 받아 매번 갱신한다.
- 조회와 설명만 한다. 대화 때문에 생기는 일이 없어 `task_id`는 항상 null이다.
- 답에 쓰는 사실은 코드가 모은다(`chat/facts.py`: 명부 등록 상태, 초안 수, 이번 달·다음 달 팀 인원, 최근 확정 발령, 최근 결정 카드의 제목·결정). 직원 이름·번호는 넣지 않는다. 사실과 대화 글은 LLM의 데이터 블록으로만 들어간다.
- LLM은 회사 AI 키가 있으면 그 값, 없으면 `HR_LLM_*`·`LLM_*`. 설정이 없으면 409 `LLM_NOT_CONFIGURED`. 저장은 hr SQLite의 `hr_chat_threads`.
- 한계: LLM이 쓴 문장 속 숫자를 코드가 다시 검증하지는 않는다. 최근 결정 카드는 아카이브가 아니라 인사 저장소에서 읽는다(10장).

## 7. 조직 변동 (`org/`)
화면은 `/org`(조직 변동). 순서는 처음 직원 등록 → 확정 → "전 직원 등록 완료" → 발령 입력·확정 → 팀 예산 확정이다.
- 팀 이름은 조직도(`org.yaml`)에 있는 것만 받는다. 확정할 때 앞선 확정 기록과 맞지 않으면(없는 사람의 이동 등) 확정하지 않는다.
- 발령일이 1일이면 그 달부터, 아니면 다음 달 1일부터 인원에 센다.
- `team_headcount`: 확정 기록이 없으면 예시 명부(조직도 `members`, 캣북스만. 다른 회사는 0명)로 세고 `example: true`. 확정 기록이 있어도 등록 완료 전이면 `example: true`. 기록이 시작되기 전 달이나 조직도를 못 읽으면 0명으로 채우지 않고 실패한다.
- 전체 직원 수는 `HR_EXPECTED_MEMBERS`(없으면 6).
- 팀 예산 = 그달 1일 팀 인원 × 인당 월 단가(재무 설정). 확정할 때 보던 값(`signature`)이 바뀌었거나, 인원을 못 받았거나, 예시 인원이면 재무가 기록하지 않는다(`STALE`·`TEAM_HEADCOUNT_UNAVAILABLE`·`EXAMPLE_HEADCOUNT`).
- 근거 카드: 아카이브가 확정된 업무 결정 카드에서 찾는다(임베딩 코사인, 하한 기본 0.71. 임베딩을 못 쓰면 글자 겹침). 사람이 고른 카드만 `basis_card_id`로 저장한다.
- LLM 두 기능: 문장 나누기는 팀·직원 번호·날짜·현재 소속을 코드가 다시 검사해 경고한다. 설명문은 코드 값에 없는 숫자가 있거나 금액을 말하면 고정 문장으로 바꾼다.
- 평가: `eval/org-change-rules.md`(합성 데이터, 사람 확인 전).

## 8. 에이전트 평가 (`dept_eval/`)
화면은 `/agent-eval`(에이전트 평가). 설계와 이력은 `docs/notes/hr/dept-evaluation-design.md`.
- 흐름: 총괄이 단계 시간을 보냄 → 아카이브가 카드에 저장하며 `judge_step_timings`로 판정을 받음 → 아카이브가 `request_agent_diagnosis` → 반복이면 총괄이 규칙으로 진단해 해당 에이전트에 전달.
- 기준값 `criteria.toml` 3판(2026-11-12, 임시값): 단계마다 총괄이 보낸 기준 시간(없으면 30초) 이내이고 시도 1회면 제때. 긴 작업은 응답 사이가 300초를 넘으면 응답 끊김.
- 판정: `normal`·`check`·`silent`·`no_record`·`blocked`·`handed_off`·`approval_expired`·`in_progress`(화면의 점에는 `absent`도 있다).
- 평가 단계 17개(`stages.py`): 인프라 2, 데이터분석 3, 개발 2, 고객지원 2, 마케팅 4, 재무 1, 아카이브 3. 제외 3개(`cause_check`·`recovery`·`end_notice`). 표에 없는 단계는 판정하지 않는다.
- 진단 요청 조건(임시값): 같은 (에이전트, 단계)의 판정 가능한 기록이 3건 이상이고 최근 3건 중 확인 필요·응답 끊김이 2건 이상.

## 9. 근무 상태·휴가 (`roster/presence.py`)
- 휴가는 `leaves` 표에 기간만 저장한다(사유·종류·출퇴근 시각 없음). 취소는 지우지 않고 `cancelled_by`·`cancelled_at`만 남기며, 취소한 기록은 상태 계산과 같은 기간 중복 확인에서 뺀다. 감사 로그에는 휴가 ID만 남는다.
- 상태 계산: 휴가 기간(서울 날짜, 양 끝 포함)이면 휴가 중, 아니면 교대 안이면 근무 중, 아니면 교대 외.
- 보유 기간은 3년(`HR_LEAVE_RETENTION_DAYS`, 늘리는 것만). 지금은 지울 건수만 센다
  (`roster/leave_retention.py`). 실제 삭제는 안전 관문에 새 액션을 등록한 뒤 켠다.
- 화면은 없다. dashboard-api의 `/api/dashboard/presence`·`/presence/leaves`는 `DASHBOARD_PRESENCE_ENABLED=1`일 때만 열린다(기본 꺼짐).

## 10. 알려진 한계 (2026-11-28 확인)
- 목 모드가 아니면 명부의 직원·담당·교대를 넣는 곳이 없다(영역만 조직도에서 넣는다). 새 저장소에서는 `get_roster`·`get_presence`가 비고 `record_leave`는 `UNKNOWN_MEMBER`다. 조직 변동의 확정 기록과는 이어지지 않는다.
- `record_org_change`의 근거 카드 확인과 직접 대화의 최근 결정은 인사 저장소를 읽는다. 아카이브가 별도 파일(`ARCHIVE_DB_PATH`, `run_all.sh`는 `.data/archive.db`가 있으면 지정)을 쓰면, 아카이브에만 있는 카드를 근거로 골라 저장할 때 `UNKNOWN_CARD`가 된다(목 모드의 임시 파일 두 개로 확인).
- `get_roster`·`list_handovers`·`list_open_questions`는 `handover` 서비스에만 있어, 접힌 동안에는 꺼진 서비스로 처리된다(dashboard-api 조회는 빈 값).
- 평가 기준 시간은 로컬 기록으로 잡은 임시값이다. 에이전트 안에서 외부를 기다린 시간도 일한 시간에 들어간다.
- 총괄에 나중에 생긴 단계 `past_fix`·`compensation_sns_draft`·`apology_sns_draft`는 평가하지 않는다.
- 평가는 아카이브 `list_cards`의 최근 200장 안에 있는 이슈만 본다.
- 진단 전달은 알림이라 에이전트를 빠르게 하지 않는다. `criteria.toml`의 `daily_limit_per_agent`는 총괄이 읽지 않는다(하루 1건은 총괄 코드 값).
