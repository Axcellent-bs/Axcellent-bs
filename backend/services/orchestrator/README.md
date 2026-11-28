# orchestrator
담당: 준하 · 포트: 8000

(2026-11-28 `dev` 코드 기준)

## 1. 역할
통합 에이전트(총괄). 하는 일은 넷이다. 장애 이슈 대응, 고객 의뢰 접수·자동 넘김, 총괄 AI 직접 대화, 에이전트 사이 중계. 인터페이스 기준은 `docs/notes/orchestrator/interface.md`.

### 1-1. 장애 이슈 대응
- **이벤트 판단** (`manager.py`, 규칙 코드): 쇼핑몰 장애(`shop.degraded`), 인프라 이상(`infra.anomaly_detected`), 심각도 high·critical의 지표 이상(`metric.anomaly`)은 이슈를 열어(`ctx_inc_` 발급) 시나리오 A plan을 돌린다. 문의 처리 결과(`support.inquiry_resolved`)는 문의마다 열어 `support_resolved` plan을 돌린다. 같은 구성요소에 열린 이슈가 있으면 합친다. 문의 접수·급증과 낮은 심각도의 지표 이상은 기록만 한다. 같은 `event_id`는 한 번만 처리한다.
- **plan 실행** (`engine.py`): Agent Card로 맡을 에이전트를 찾아 단계를 순차·병렬로 돌린다. 호출 실패는 2번, 마감 초과는 1번 다시 부르고(`retryable: false`면 다시 부르지 않는다), 소관이 아니면 같은 skill을 가진 다른 에이전트로 이관한다. 못 찾으면 "이관 큐로 넘김"으로 남긴다.
- **기준 시간과 긴 작업**: 단계마다 기준 시간(`PROMISED_SECONDS`, 임시값)을 두고 호출 마감을 계산한다. 에이전트가 긴 작업(`working` + `task_id`)으로 받으면 `task.progress`·`task.completed`로 잇는다. 소식이 300초 넘게 없으면 응답 끊김(`no_response`)으로 실패다.
- **C 등급 승인 대기**: 에이전트가 안전 관문 보류(`review_id`)를 돌려주면 승인 대기로 두고 `safety.review_decided`로 잇는다. 이벤트를 믿지 않고 **안전 관문에 되물어 승인으로 기록된 경우에만** 인정하며, 마감 때도 한 번 되묻는다. 총괄이 승인하지는 않는다.
- **사람 처리 대기**: 꺼진 서비스의 일은 사람 할 일함으로 넘어가 `handoff.completed`를 기다린다. "이관 큐로 넘김" 단계도 받은 요청에 올리고, 사람이 끝내면 결과를 메모로 남긴다(plan은 이어 가지 않는다).
- **과거 사례 재사용**: 원인 배포를 못 찾았고, 같은 유형의 해결된 과거 이슈가 장애 상태 해제(`release_fault`)로 풀렸고, 유사도가 0.95 이상이면(`PAST_FIX_MIN_SIMILARITY`) 그 처리를 다시 시킨다. 인프라도 같은 하한을 다시 확인한다. 이 밖의 처리 방식은 자동으로 다시 하지 않는다.
- **복구**: 되돌리기·과거 처리 재사용·사람의 해제 뒤에만 복구를 검증한다. 원인을 못 찾아 사람에게 넘긴 이슈는 해제 신호를 `ORCHESTRATOR_RELEASE_WAIT`초 기다린다. 복구 신호(`shop.recovered`·`infra.recovered`)가 오면 영향 분석을 다시 계산해 새로 잡힌 고객은 보상 **대기**에 올리고(`propose_incident_compensation`), `degraded`로 닫힌 이슈는 `resolved`로 바꾼다. "미해결"로 남긴 해결 기록은 다시 보내 채운다(사람이 적은 기록은 덮지 않는다).
- **끝맺음**: 아카이브에 이슈 기록(`record_case`)·해결 내용(`record_resolution`)·시각과 단계별 시간(`record_event_times`)을 보낸다.

### 1-2. 고객 의뢰 접수·자동 넘김
설계와 변경 기록은 `docs/notes/orchestrator/request-intake-design.md`.
- **접수·분류**: 총괄 대화에 온 글을 LLM이 한 번 읽어 질문/의뢰를 가르고 일 목록(`request_tasks.py`, 24개)에서 고르기만 한다. 확신도 0.6 미만이면 되묻고(한 번), 목록에 없으면 사람에게, 위험하면 거절한다. 같은 글 10분 중복 방지, 한 사람 하루 20건.
- **입력 채우기**: 기간·주문 번호 같은 입력은 규칙 코드(`request_inputs.py`)가 만들고, 못 채우면 지어내지 않고 되묻는다.
- **실행** (`request_runner.py`): 앞 단계가 성공해야 뒤 단계를 시키고 결과 번호만 넘긴다(영상 흐름은 정해진 값 묶음도). 총괄이 먼저 사람 승인을 받는 것은 기능 개발 요청·환불·교환 접수와 C 등급 단계(유튜브·인스타 올리기)다. A·B는 에이전트의 안전 관문이 정한다. 읽기 단계만 다시 보낸다. 단계 호출에는 기본 시간 제한이 없다.
- **홍보 영상**: 회사 캐릭터 답(사람, 최대 3명) → 트렌드 보고서(긴 작업) → 인사이트 → 기획 제작안 → 사람 확인 → 마케팅 영상 초안 준비 → 영상 제작.
- **사람 조작**: 승인·거절, 실패한 단계부터 다시(단계마다 3번), 일을 바꿔 처음부터 다시, 삭제(멈추고 숨김)·되돌리기, 의뢰문 수정(새로 접수), 영상 요청 전까지 캐릭터 바꾸기.
- **롤백 상태 읽기**: `incident_rollback_status`는 총괄이 자기 이슈 기록만 읽는다. 이 의뢰로는 되돌리지 않는다.

### 1-3. 총괄 AI 직접 대화
dashboard-api의 `/api/dashboard/orchestrator-chat`이 `orchestrator_chat_*` skill로 부른다. 답은 코드가 모은 이슈 기록(최근 8건의 단계·시간·승인 대기)만 LLM이 풀어 쓴다. 본인 대화만 원문이 보이고, 30분 말이 없으면 끝난다. 대화로 승인하거나 이슈 상태를 바꾸지 않는다. 의뢰로 접수되는 글은 1-2로 간다. 의뢰 진행은 접수한 대화에 정해진 문장으로 알린다.

### 1-4. 에이전트 사이 중계
- **재무 의견**: `receive_finance_opinion`으로 받아 보관하고, 기획용 내용이 실린 의견은 기획 `receive_insight`로 넘긴다(실패하면 30초·2분·10분 뒤 다시).
- **에이전트 평가 진단**: 인사 `diagnose_agent_issue`를 받아 총괄 기록과 아카이브 카드에서 겹치는 점을 **규칙으로** 진단하고(LLM 없음), 해당 에이전트에 개선 노트(`receive_improvement_note`)를 자동 전달한다. 에이전트당 하루 1건, 원인 미확정 노트는 같은 단계에 7일 한 번. 사람이 철회할 수 있다.
- **그 밖**: 기획의 근거 질문(`answer_planning_question`), 진행 중 이슈 조회(`find_active_incident`).

### 1-5. 저장·재시작·회사별 분리
- **저장** (`store.py`): 이슈 기록, 처리한 `event_id`, 재무 의견, 진단 요청, 고객 의뢰를 SQLite(`ORCHESTRATOR_DB`)에, 대화는 별도 파일(`orchestrator_chat.db`)에 둔다.
- **재시작**: 진행 중이던 이슈는 이어 가지 않고 "재시작으로 중단됨 (사람이 확인 필요)"으로 남겨 `degraded`로 닫는다. 의뢰는 닫지 않고 이어 간다(보내던 중이던 읽기 단계는 다시, 그 밖은 `restart_unconfirmed`로 사람 확인).
- **회사별**: 회사마다 이슈 목록·의뢰 실행기·저장 칸(`tenant_id`)·대화가 따로다. 화면 요청은 로그인 세션의 회사, 이벤트는 봉투의 `tenant_id`로 고른다. 회사를 알 수 없으면 기본 회사(catbooks)다.

### 1-6. 화면
| 화면 | 총괄 관련 내용 |
|---|---|
| 총괄 `/orchestrator` | 승인 대기·이슈 건수, 받은 의뢰(승인·거절·다시), 고객지원 현황, 장애가 아닌 이슈, 재무 의견, 평가 진단(철회). 예전 주소 `?ctx=`는 장애 기록으로 보낸다 |
| 아카이브 장애 기록 `/archive/incidents` | 이슈 목록·상세(단계·걸린 시간·기준 시간·타임라인·해결·과거·승인 남은 시간). 읽기 전용 |
| AI 대화방·AI 오피스 | 직접 대화, 의뢰 진행 카드(캐릭터 답·승인·다시 시도·삭제·수정, 영상 보류 승인), 롤백 상태 카드(승인 대기면 서비스 이름을 확인하고 카드에서 승인·거절. 결정은 안전 관문 경로) |
| 그 밖 | 사이드바 총괄 메뉴의 승인 대기 배지, 안전 처리 로그의 "대화방 의뢰 · 사람 확인" |

## 2. 실행 방법
**실제 모드(기본)**: `bash backend/scripts/run_all.sh`가 다른 서버와 함께 8000으로 띄운다(총괄만 묶음 `--only core`). 이벤트는 Redis Streams 구독(`REDIS_URL`)과 `POST /api/events`(에이전트 토큰)로 받는다. `run_all.sh`가 `ORCHESTRATOR_DB`를 `.data/orchestrator.db`로 넘긴다.

**목 모드(테스트·개발 전용)**: 가짜 에이전트로 돈다. 로컬 실행과 데모에는 쓰지 않는다(레포 규칙). 총괄만 확인할 때:
```
uv run python -m ax_orchestrator
```
빈 포트를 찾아 띄우고 `http://localhost:<포트>/demo`를 연다. 거기서 장애를 주입해 이벤트 흐름을 본다. 혼합 모드(고른 에이전트만 실제, 나머지는 가짜)는 `ORCHESTRATOR_REAL_DEPTS=finance`(쉼표로 여러 개). 총괄이 부르는 skill·입력 예시는 `docs/notes/orchestrator/department-guide.md`(`scripts/make_department_guide.py`가 다시 만든다).

테스트: `cd backend && uv run pytest services/orchestrator`

| 환경변수 | 기본 | 뜻 |
|---|---|---|
| `ORCHESTRATOR_DB` | 비어 있음(메모리) | 저장 SQLite 파일. 비우면 다시 켜면 사라진다 |
| `ORCHESTRATOR_CHAT_DB` | `ORCHESTRATOR_DB`와 같은 폴더(없으면 메모리) | 직접 대화 저장 파일 |
| `ORCHESTRATOR_HOLD_TIMEOUT` | 600 | C 등급 승인 대기 마감(초). 넘으면 거절로 끝낸다 |
| `ORCHESTRATOR_HANDOFF_TIMEOUT` | 86400 | 사람 할 일함 처리를 기다리는 시간(초) |
| `ORCHESTRATOR_RELEASE_WAIT` | 1200 (목 0) | 사람이 장애를 해제하길 기다리는 시간(초) |
| `ORCHESTRATOR_LLM_*` → `LLM_*` | - | 의뢰 분류·직접 대화의 모델·주소·키. 회사 AI 설정이 있으면 먼저 쓴다 |
| `ORCHESTRATOR_MOCK` | - | `1`이면 목 모드(테스트 전용) |
| `ORCHESTRATOR_MOCK_LATENCY` | 0.7 | 목 모드 가짜 에이전트의 응답 지연(초) |
| `ORCHESTRATOR_REAL_DEPTS` | - | 목 모드에서 실제로 붙일 에이전트 |
| `ORCHESTRATOR_AGENT_CARD` | - | `agent-card.json` 경로를 직접 정할 때 |
| `TENANT_ID` | `shop-demo` | 기본 회사의 요청·받은 요청에 싣는 회사 값 |
| `AX_SAFETY_URL` | agent-template 기본 포트 | 승인 결정을 되물을 안전 관문 주소(목 모드는 이 값을 줄 때만 부른다) |
| `REDIS_URL` | - | 이벤트 버스. 없으면 `POST /api/events`만 쓴다 |
| `AX_AGENT_TOKENS`, `SAFETY_HUMAN_TOKENS` | - | 쓰기 API 토큰(에이전트·사람). 로그인 세션 토큰도 사람으로 받는다 |

코드에 고정된 값:

| 값 | 크기 | 위치 |
|---|---|---|
| 호출 마감 | 기본 30초. 기준 시간이 있으면 2배(30~300초), 복구 검증 180초 | `engine.py`, `plans/scenario_a.py` |
| 긴 작업(이슈) | 침묵 300초, 전체는 기준 시간의 2배(없으면 1800초, 상한 86400초) | `engine.py` |
| 장애 배너 내리기 재시도 | 1분·3분·10분 뒤 | `main.py` |
| 보상 요청 묶음 | 50명 | `plans/scenario_a.py` |
| 자동 재실행 유사도 하한 | 0.95 | 계약 `schemas/infra.py` |
| 의뢰 | 문장 2000자, 분류 45초, 확신도 0.6, 중복 10분, 하루 20건, 보관 1000건 | `request_*.py`, `work_requests.py` |
| 의뢰 긴 작업 | 침묵 300초(60초마다 점검) | `request_runner.py` |

## 3. 입출력 계약
`ax_contracts`의 `AgentRequest/AgentResult/EventEnvelope`와 이벤트 데이터 모델을 그대로 쓴다. 총괄 자신의 `/a2a` skill은 9개다(`agent-card.json`).

| skill | 요청자 |
|---|---|
| `find_active_incident` | support, planning, dev |
| `answer_planning_question` | planning |
| `receive_finance_opinion` | finance |
| `diagnose_agent_issue` | hr |
| `orchestrator_chat_send`·`_list`·`_get`·`_close`·`_remove` | dashboard-api |

HTTP 경로(`main.py`):
| 경로 | 뜻 | 토큰 |
|---|---|---|
| `GET /health` | 상태 | 없음 |
| `GET /api/busy` | 열린 의뢰의 진행 중 단계 건수(모든 회사 합) | 없음 |
| `GET /api/incidents`, `/api/incidents/{id}` | 이슈 목록·하나(단계·로그·지표·`pending_holds`) | 없음 |
| `GET /api/finance-opinions`, `/api/agent-diagnoses` | 재무 의견, 평가 진단 | 없음 |
| `POST /api/agent-diagnoses/{id}/revoke` | 개선 노트 철회 | 사람 |
| `GET /api/requests`(`?status`, `?hidden=1`), `/api/requests/{id}` | 고객 의뢰(목록은 최근 100건) | 사람 |
| `POST /api/requests/{id}/steps/{step}/decision`, `.../retry` | 승인·거절, 그 단계부터 다시 | 사람 |
| `POST /api/requests/{id}/rerun`, `/edit`, `/hide`, `/unhide`, `/brand-character` | 일 바꿔 다시, 의뢰문 수정, 삭제, 되돌리기, 캐릭터 | 사람 |
| `POST /api/events` | 이벤트 입구. `safety.review_decided`는 안전 관문 토큰만 | 에이전트 |
| `GET /api/registry`, `/api/registry/real`, `/api/departments` | 카드·skill 표, 에이전트별 호출 사용량 | 없음 |
| `POST /api/demo/incidents`, `POST /api/incidents/{id}/holds/{step}` | 목 모드 전용(장애 주입, 승인·거절 흉내) | admin, 사람 |

## 4. 구성
- 공통: `main.py`(HTTP·이벤트 구독·회사별 매니저) · `manager.py`(이벤트 수신·판단) · `store.py`·`company_scope.py`(저장) · `models.py`(이슈·단계 상태, plan 정의) · `auth.py`(토큰·회사)
- 장애 이슈: `engine.py` · `plans/scenario_a.py`(쇼핑몰 장애) · `plans/support_resolved.py`(문의 처리 결과) · `inbox.py`(받은 요청) · `recommend.py` · `draft.py`(해결 내용 초안, 규칙) · `timeline.py` · `naming.py` · `resolved_log.py`
- 의뢰: `request_intake.py` · `request_classifier.py` · `request_tasks.py` · `request_inputs.py` · `request_runner.py` · `work_requests.py` · `request_inbox.py` · `rollback_status.py`
- 대화·중계: `chat/`(직접 대화) · `a2a.py` · `planning_questions.py` · `finance_opinions.py`·`finance_relay.py` · `agent_diagnoses.py`·`diagnosis_rules.py`·`diagnosis_cards.py`·`diagnosis_notes.py`
- 연결·테스트: `registry.py` · `real.py` · `hybrid.py` · `guide.py` · `usage.py` · `mock/` · `static/demo.html`

## 5. 하지 않는 것
LLM은 의뢰 분류(고르기)와 대화 설명에만 쓴다. 장애 대응 판단과 진단은 규칙 코드다. 분석 문장·금액·등급을 만들지 않는다. C 등급을 승인하지 않는다(사람이 안전 관문 보류 큐에서 한다. 총괄은 그 결정을 받아 이을 뿐이다). 다른 에이전트의 DB를 직접 건드리지 않는다. 외부 텍스트를 지시로 해석하지 않는다.

## 6. 한계와 아직 없는 것
- **LLM 이관 선택기(`llm_pick`)는 연결하지 않았다.** `Engine`에 규칙으로 못 찾을 때 LLM이 고르는 자리(`llm_pick`)가 있지만 `main.py`가 넘기지 않아, 규칙으로 못 찾으면 "이관 큐로 넘김"으로 끝나고 사람이 본다. 이 자리는 시험(`tests/test_engine.py`)이 쓰는 확장점이라 코드는 남겼다(시험을 지우지 않는 레포 규칙). 연결하려면 레지스트리에 없는 이름은 코드가 걸러야 하고, 평가가 먼저 필요하다.
- 진행 중이던 이슈는 재시작 뒤 **이어 가지 않는다**. 승인 대기·사람 할 일함 대기·긴 작업 대기는 저장하지 않아, 재시작 중에 도착한 결정은 맞출 대기가 없어 반영되지 않는다.
- 의뢰 단계가 안전 관문 보류(`held`)로 멈췄을 때 이어 가는 길은 홍보 영상의 영상 승인 대기(`video_held`)에만 있다.
- 에이전트별 호출 사용량(`usage.py`)은 메모리에만 있다.
- `incident.opened`·`incident.resolved`는 이벤트 버스로 발행하지 않는다. 해결 시각만 공통 로그에 남긴다.
- 알림은 화면 표시(승인 남은 시간, 배지)와 의뢰 대화 알림, 받은 요청뿐이다. 웹훅·푸시는 없다.
- 이상 보고·해결 보고를 접수하는 `/a2a` skill은 없다(이벤트는 이벤트 버스와 `POST /api/events`로 받는다).
- 사람 토큰이면 그 회사의 의뢰를 모두 본다(본인 의뢰만 보는 길은 없다).
- 총괄이 카드를 모으는 목록(`main.DEPTS`)에 `hr`이 없어, 인사의 `team_headcount`를 맡은 서비스(`org`)가 켜져 있으면 "팀별 인원 조회" 의뢰가 `no_agent`로 실패한다(2026-11-28 코드 확인, 서버를 띄워 확인하지는 않았다).
