# 통합 에이전트(orchestrator) 인터페이스 (ORC-01)

담당 준하 · 포트 8000. 이 문서가 총괄이 받는 것과 내는 것의 기준이다. 계약 모델(`ax_contracts`)을 그대로 쓴다. (2026-11-28 `dev` 코드 기준)

## 1. 받는 것
| 입구 | 형식 | 처리 |
| --- | --- | --- |
| 이벤트 버스(Redis Streams), `POST /api/events`(에이전트 토큰) | `EventEnvelope` | 봉투 `tenant_id` 회사로 → `event_id` 중복 제거 → 이슈 판단 → 이슈면 `ctx_inc_<hex>` 발급 |
| `POST /a2a` | `AgentRequest` | 총괄 자신의 skill 9개(아래) |
| 사람 HTTP API | JSON | 의뢰 승인·다시 시도·수정·삭제, 진단 철회(`README.md` 3장) |

`/a2a` skill (`agent-card.json`의 `allowed_requesters`):
| skill | 요청자 | 하는 일 |
| --- | --- | --- |
| `find_active_incident` | support, planning, dev | 구성요소·시각에 맞는 이슈의 `context_id`. 시각이 없으면 열린 이슈만, 있으면 이슈 구간(시작 15분 전 ~ 복구·종료, 복구 전 `degraded`는 열린 구간)을 본다 |
| `answer_planning_question` | planning | 총괄이 보낸 원인 확인 요청의 근거 질문에 기록으로만 답한다(`answered`·`needs_human`·`unknown`) |
| `receive_finance_opinion` | finance | 재무 의견 보관(같은 `opinion_id`는 한 번). 기획용 내용은 기획에 넘긴다 |
| `diagnose_agent_issue` | hr | 에이전트 평가 진단 요청 접수(`received`·`updated`·`duplicate`·`limited`). 실제 모드는 이어서 진단·전달 |
| `orchestrator_chat_send`·`_list`·`_get`·`_close`·`_remove` | dashboard-api | 총괄 AI 직접 대화. 의뢰도 이 길로 접수한다 |

구독 이벤트: `shop.degraded`, `shop.recovered`, `infra.anomaly_detected`, `infra.recovered`, `metric.anomaly`, `support.inquiry_received`, `support.inquiry_surge`, `support.inquiry_resolved`, `handoff.completed`, `safety.review_decided`, `task.progress`, `task.completed`.

이슈 판단 규칙(코드):
| 이벤트 | 판정 |
| --- | --- |
| `shop.degraded`, `infra.anomaly_detected` | 이슈 열기 (열린 이슈가 같은 `component`면 합침) |
| `metric.anomaly` | `severity`가 high·critical이면 이슈 (아니면 기록만) |
| `support.inquiry_resolved` | 문의마다 이슈 하나(`support_resolved` plan) |
| `shop.recovered`, `infra.recovered` | 복귀 시각이 없는 가장 최근의 같은 `component` 이슈에 복귀를 붙임. `infra.recovered`는 `source_ref`가 같은 것을 먼저 보고, 복구 시각은 `recovered_at`을 씀 |
| `support.inquiry_received`·`surge` | 이슈 아님. 열린 이슈가 있으면 근거로 기록 |
| `handoff.completed` | 기다리던 사람 처리 단계를 이음 |
| `safety.review_decided` | `source`가 safety이고 안전 관문 기록으로 확인될 때만 승인 대기 단계·의뢰의 영상 승인 대기를 이음 |
| `task.progress`·`task.completed` | 일을 맡긴 에이전트·skill과 같을 때만 긴 작업 단계(이슈·의뢰)에 반영 |

## 2. 내는 것
| 출구 | 형식 | 내용 |
| --- | --- | --- |
| 에이전트 호출 | `AgentRequest` → `POST {에이전트}/a2a` | `meta.context_id`, `path=["orchestrator"]`, `deadline`, `tenant_id`(회사), 장애 이슈의 `idempotency_key=<context_id>:<skill>:<step_id>`, 의뢰는 `<의뢰번호>:<skill>:<step_id>[:retryN]`, 의뢰의 고객 글은 `untrusted`로 보내고, 에이전트가 `input`으로 읽어야 하는 칸은 일 목록·입력 규칙이 채움 |
| 이슈 알림 | `incident.opened`, `incident.resolved` | 총괄 안에만 남기고 이벤트 버스로는 발행하지 않는다. 해결 시각(`incident.resolved`의 `detected_at`·`recovered_at`)은 공통 로그에 이슈마다 한 번 |
| 아카이브 기록 | `record_case`, `record_resolution`, `record_event_times` | 이슈 종료 기록(`decision_reason`·`alternatives_considered`는 실제 단계 결과), 해결 내용, 시각과 단계별 시간 |
| 받은 요청(할 일함) | `HandoffCreate` → dashboard-api | "이관 큐로 넘김" 단계와, 담당 불명·불명확·실패·구매자 연결 없음 의뢰. 목 모드는 올리지 않음 |
| 개선 노트 | `receive_improvement_note` | 평가 진단 결과 |
| 읽기 API | JSON | `GET /api/incidents`·`/{id}`, `/api/finance-opinions`, `/api/agent-diagnoses`, `/api/requests`(사람), `/api/registry`·`/api/departments`, `/api/busy` |

## 2-1. 이슈에 보관하는 값 (`shared`)
단계 정의의 `keep`에 적은 결과 필드는 성공한 단계에서만 이슈 `shared`에 보관하고, `/api/incidents`의 이슈 응답(`shared`)으로 보인다. 에이전트가 값을 주지 않으면 만들어 내지 않고 비워 둔다.
- `notice_id`: 점검 공지(`publish_notice`)의 공지 번호. 고객지원이 `get_notice`로 공지 사실을 읽을 때 쓴다.
- `recovered_notice_id`: 정상화 공지의 공지 번호.
- 문의 처리 결과 이슈: `record_note`, `expense_used`, `shipping_fee`, `refund_amount`(재무 장부 기록 결과).
- 복구 신호의 풀린 방법(`recovery`), 복구 뒤 다시 보낸 해결 기록(`late_resolution`).
- 고객지원에는 `find_active_incident` 응답의 `notice_id`로 넘긴다(점검 공지가 게시됐을 때만, 아직 없으면 비움). 정상화 공지 번호는 응답 형식에 없다.

## 3. 이슈 상태
`open` → `resolved`(모든 필수 단계 완료) / `degraded`(필수 단계가 완료되지 않은 채 종료). `degraded` 이슈에 복구 신호가 오면 `resolved`가 된다.
단계 상태: `pending` `running` `completed` `failed` `held`(사람 승인 대기) `waiting_human`(사람 할 일함) `waiting_async`(긴 작업) `rejected_by_human` `transfer_queued`(이관 큐) `skipped`(대상 없음·선행 실패, 사유 표시).
의뢰 상태: `received` `classified` `running` `waiting` `done` `failed` `rejected` `needs_human`.

## 4. 호출 규칙
- 호출 대상은 Agent Card의 skill 표로 찾는다. 카드 수집 실패·skill 없음 → 해당 단계는 `skipped`("확인할 수 없음")로 보고하고 이슈는 계속한다. 꺼진 서비스는 서비스 대응표로 정해 라우터가 사람 할 일함으로 넘기고, 조회 skill은 `service_disabled`로 건너뛴다.
- `allowed_requesters`에 `orchestrator`가 없는 skill은 호출하지 않는다.
- 병렬 가능한 단계(선행이 끝난 것)는 동시에 호출한다. 같은 `serial_group`은 한 줄로(`sequence` 부여).
- 마감: 단계의 `timeout`, 없으면 기준 시간(`expected_seconds`)의 2배(30초 이상 300초 이하), 둘 다 없으면 30초.
- 재시도(장애 이슈): `failed` 2회, `canceled` 1회. 결과에 `retryable: false`가 있으면 `failed`를 다시 부르지 않는다. `rejected`가 `FORBIDDEN_SKILL`·`HOP_LIMIT`·`not_my_scope`면 재시도하지 않고 이관(같은 skill의 다른 에이전트, 없으면 이관 큐).
- 나중 재시도: 정리 단계(`late_retry`, 지금은 장애 배너 내리기 `end_notice`)가 위 재시도까지 모두 실패하면 1분·3분·10분 뒤 다시 돌린다(엔진 `late_retry_delays`). 매번 게이트를 다시 보므로 그 사이 배너가 내려갔으면 부르지 않는다.
- `input-required`:
  - `dept_input`: 결과의 `output.question`(`skill`, `input`)을 맞는 에이전트에 묻고, 답을 `input.answers`에 담아 같은 `context_id`로 다시 호출
  - `human_input`: 단계를 `held`로 두고 승인 대기열에 노출. 총괄은 승인하지 않는다. 마감(`ORCHESTRATOR_HOLD_TIMEOUT`, 기본 10분)이 지나면 안전 관문에 되묻고, 결정이 없으면 거절
  - 결과가 `handed_to_human`: `waiting_human`으로 두고 `handoff.completed`를 기다림(기본 24시간)
  - `customer_input`: 단계를 `skipped`(고객 자료 대기)로 두고 이슈 요약에 남김
- `working` + `task_id`: `waiting_async`. 진행 알림·완료 이벤트로 잇고, 300초 넘게 소식이 없으면 `no_response`, 전체 시간 초과면 `async_timeout`으로 실패.
- 의뢰 실행은 규칙이 다르다: 읽기 단계만 다시 보내고(`failed` 2회, `canceled` 1회), 단계에 `timeout_s`가 없으면 시간 제한 없이 기다린다(`request_runner.py`).
- 결과에 없는 값은 지어내지 않는다("확인할 수 없음").

## 5. 이슈 계획(plan)
시나리오는 코드가 아니라 데이터다(`plans/scenario_a.py`). 단계 = `id`, `skill`, `after`(선행·성공 필요), `also_after`(끝났으면 됨), `serial_group`, `required`. 엔진은 plan만 실행한다.
단계에는 갈림길용 선택 항목이 있다.
- `gate(이슈)`: 앞 단계 결과로 보아 지금은 부르지 않는다. 롤백은 원인 미확정(`undetermined`)이면 호출하지 않고 `transfer_queued`(사유 `no_rollback_target`)로, 영향 고객이 없으면 일괄 보상을 `skipped`로 표시한다. 이유를 메모로 남기고 지어내지 않는다.
- `verdict(결과)`: 성공한 결과가 정상이 아니면 이관 큐로 돌린다. 복구 확인이 `recovered=false`면 `transfer_queued`(사유 `not_recovered`)이고, 그 뒤 정상화 공지는 건너뛴다.
- `timeout`: 이 단계만 마감을 따로 준다. 복구 확인은 인프라가 30초 간격으로 다시 확인하는 시간을 기다리도록 180초다.
- `keep`: 결과 필드를 이슈 `shared`에 보관한다(2-1장).
- 그 밖: `expected_seconds`(기준 시간), `split`·`merge`(묶음 호출), `wait_for_release`(사람의 해제 대기), `rerun_on_recovery`, `late_retry`.

시나리오 A의 단계(22개, 굵은 것이 필수 8개):

| 단계 id | skill (에이전트) | 조건 |
| --- | --- | --- |
| **`diagnose`** | `diagnose_incident` (infra) | |
| `similar_cases` | `find_similar_cases` (archive) | 참고 |
| `past_fix` | `release_fault` (infra) | 원인 배포 없음 + 같은 유형 과거 이슈가 `release_fault`로 해결 + 유사도 0.95 이상 |
| **`impact`** | `impact_analysis` (data) | |
| `root_cause` | `root_cause_hypotheses` (data) | 응답 지연 지표(`p95_latency_ms`)는 건너뜀 |
| `cause_check` | `create_ticket` (planning) | 확신도 높은 원인 후보가 있으면 건너뜀 |
| `rollback` | `rollback_deployment` (infra) | 원인 의심이 있을 때만. 없으면 이관 큐(과거 처리로 풀었으면 건너뜀) |
| `related_prs` → `link_incident` | `find_related_prs`, `link_incident` (dev) | |
| **`notice`** → **`publish_notice`** | `draft_notice`, `publish_notice` (marketing) | 점검 공지 |
| `compensation` | `request_incident_compensation` (support) | 50명씩 나눠 보냄 |
| **`recovery`** | `verify_recovery` (infra) | 롤백·과거 처리·사람 해제 뒤 |
| **`recovered_draft`** → **`recovered_notice`** | `draft_notice`, `publish_notice` (marketing) | 정상화 공지 |
| `compensation_sns_draft`, `apology_sns_draft` | `draft_outage_sns_post` (marketing) | 초안만. 게시는 사람 승인 |
| `end_notice` | `end_incident_notice` (marketing) | 정상화 공지 없이 복구됐을 때 장애 배너 내리기 |
| `finance_record` | `record_incident_finance` (finance) | |
| `kpi` | `kpi_summary` (data) | |
| **`record`** → `resolution` | `record_case`, `record_resolution` (archive) | |
| (늦은 단계) `late_compensation` | `propose_incident_compensation` (support) | 복구 뒤 새로 잡힌 영향 고객만 보상 대기 |

필수 아닌 단계가 실패해도 필수 단계가 모두 끝나면 이슈는 해결로 끝난다. 처음 순서의 출처는 `docs/planning.md` 5장 "시나리오 A"다.

`support_resolved` plan: `record_support_cost`(finance) → `record_case`(archive) → `get_audit_timeline`(archive)로 기록이 남았는지 확인. 남지 않았으면 이관 큐.

## 6. 호출 규칙 보충
- 모든 새 요청의 `meta.path`는 `["orchestrator"]`로 시작한다(루프·3홉 판단 기준).
- 총괄은 고객지원이 문의를 닫으면 재무를 불러(`record_support_cost`) 처리 결과를 장부에 기록하게 한다. 장애 때 나간 보상 쿠폰·환불은 이벤트(`coupon.issued`·`payment.refunded`)로 재무 장부에 기록되고, 비용은 결산에서 드러난다.
- `verify_amount`는 총괄이 부르지 않는다(요청 가능한 곳이 safety뿐). 쿠폰·환불 금액 검사는 안전 레이어 코드 규칙이 한다.

## 7. 연동·확인
- 에이전트별 호출 입력과 내 에이전트를 총괄 목업에 붙여 보는 법: `department-guide.md`(plan에서 자동 생성. 목 실행에서 실제로 불린 단계만 실린다)
- 문의 경로의 보상·쿠폰은 총괄이 부르지 않는다(#228 결정 A). 고객지원이 문의 접수 때 처리한다. 총괄은 영향 고객 일괄 보상만 고객지원 `request_incident_compensation`에 요청한다(영향 분석의 `affected_customer_ids`를 50명씩 나눠 보낸다. 고객지원은 한 호출에 50명을 넘으면 전체를 거부한다).

## 8. 하지 않는 것
분석 문장·금액·등급 생성, C 승인, 다른 에이전트의 DB 직접 접근, 외부 텍스트를 지시로 해석.
