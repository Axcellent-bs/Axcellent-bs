# 대시보드 인사 관련 API 계약

대상: dashboard-api, AXcellent 화면(`frontend/`), hr. 2026-11-28 코드 기준(원본은 `shared/dashboard-api/src/ax_dashboard_api/routes.py`·`hr_client.py`).

## 1. 원칙
- 화면 → `dashboard-api`(`/api/dashboard/...`) → **에이전트 skill을 A2A로 호출**(`hr_client.py`, 토큰은 `dashboard-api`).
- 읽기와 쓰기 모두 **사람 토큰**이 필요하다(없으면 401, 에이전트·모르는 토큰이면 403).
- 응답은 성공 `{data, meta}`, 실패 `{error: {code, message}}`. 목록은 `data`가 배열이고 `meta.total`이 건수다.
- 모델은 새로 만들지 않고 계약 모델을 그대로 돌려준다(`shared/contracts/src/ax_contracts/schemas/hr.py`·`diagnosis.py`).
- 상태를 바꾸는 요청은 `idempotency_key`를 **대상을 넣어** 만든다. 같은 대상에 같은 요청을 다시 보내면 한 번만 처리한다.
- 모든 숫자(팀 인원·판정·완성도)는 서버가 계산한 값을 그대로 보여 준다. 화면이 다시 계산하지 않는다.

## 2. 엔드포인트 (`/api/dashboard` 아래)

### 조직 변동 (화면 `/org`, 목 모드는 501)
| 메서드·경로 | hr skill | 본문·질의 |
|---|---|---|
| `GET /org-changes?status` | `list_org_changes` | `draft`·`confirmed`·`rejected` |
| `POST /org-changes` | `record_org_change` | `RecordOrgChangeInput` |
| `POST /org-changes/{change_id}/decision` | `decide_org_change` | `{decision: "approve"\|"reject", note?}` |
| `POST /org-changes/basis` | `find_org_change_basis` | `{reason, limit?}` |
| `POST /org-changes/parse` | `parse_org_change_text` | `{text}` |
| `GET /org-changes/{change_id}/description` | `describe_org_change` | |
| `POST /org-roster/complete` | `set_org_roster_complete` | `{complete}` |
| `GET /org-headcount?month=YYYY-MM` | `team_headcount` | 인원을 알 수 없으면 `{available: false, month, message}` |
| `POST /org-budget/{month}/confirm` | `confirm_team_budget` | `{signature, note?}`. 확정한 사람은 토큰의 이름 |

팀 예산 숫자와 `signature`는 화면이 재무 `GET /api/finance/team-budget`에서 읽는다. 예전 "재무가 확정" 경로는 403 `decided_by_hr`이다.

### 에이전트 평가 (화면 `/agent-eval`)
| 메서드·경로 | 읽는 곳 | 비고 |
|---|---|---|
| `GET /agent-evaluation?limit` | hr `evaluate_agents` | 1~200, 기본 30. 목 모드는 빈 결과 |
| `GET /agent-diagnosis-notes?agent` | 받는 서비스의 `GET /api/improvement-notes` | 에이전트 화면의 "총괄 AI가 보낸 진단" 칸. 받는 에이전트가 아니면 404 |

진단 목록과 철회는 총괄 서버의 `GET /api/agent-diagnoses`, `POST /api/agent-diagnoses/{id}/revoke`(사람 토큰)다.

### 근무 상태·휴가 (화면 없음)
`DASHBOARD_PRESENCE_ENABLED=1`이 아니면 404 `PRESENCE_DISABLED`, 목 모드는 501.

| 메서드·경로 | hr skill | 본문 |
|---|---|---|
| `GET /presence?area` | `get_presence` | 상세(휴가 기간·입력자) 포함 |
| `POST /presence/leaves` | `record_leave` | `{member_id, start_date, end_date}`. 다른 칸은 422 |
| `POST /presence/leaves/{leave_id}/cancel` | `cancel_leave` | |

### 명부·인수인계 (`handover` 서비스, 접음)
`GET /roster`, `GET /handovers`, `GET /handovers/{handover_id}`, `GET /handover-questions`, `POST /handover-questions/{question_id}/answer`.
서비스가 꺼진 동안 조회는 빈 값이고 `meta.unavailable`에 이유가 남는다. 답변 쓰기는 503 `SERVICE_DISABLED`다. 화면은 지웠다.

### 아카이브 AI로 옮겨간 경로
`/candidate-cards`, `/candidate-cards/{card_id}/decision`, `/decision-cards`, `/hr-activity/{context_id}`, `/plan-checks`, `/duplicate-groups`, `/duplicate-groups/{group_id}/decision`, `/cards/{card_id}/restore-merge`, `/incidents/{context_id}/resolution`은 이름은 그대로이고 `archive_client`가 아카이브를 부른다.

### 폐기 예정
`/onboardings`, `/assignment-changes`와 그 하위 경로는 hr에서 기능을 뺐다. 조회는 빈 목록, 쓰기는 410 `ENDPOINT_RETIRED`다.

## 3. 요청 본문 (인수인계)
| 경로 | 본문 | 비고 |
|---|---|---|
| `POST /handover-questions/{id}/answer` | `{"question_id": "…", "answer": "…", "idempotency_key": "…"}` | 계약 `HandoverAnswerRequest`. 경로와 본문의 `question_id`가 같아야 한다. 같은 답은 한 번만 반영된다 |

## 4. 응답 필드 요약
- `ListOrgChangesOutput`: `changes[]`(`change_id`·`member_id`·`kind`·`from_team`·`to_team`·`effective_date`·`counts_from_month`·`status`·`note`·`basis_card_id`·`basis_title`·`created_at`·`decided_at`), `registered_members`, `expected_members`, `roster_complete`.
- `TeamHeadcountOutput`: `month`, `rows[]`(`team`·`headcount`), `basis`, `example`. 이름·직원 ID는 없다.
- `ParseOrgChangeTextOutput`: `available`, `suggestion`, `warnings[]`, `message`. `DescribeOrgChangeOutput`: `month`, `deltas[]`, `text`, `fallback`, `llm_used`.
- `FindOrgChangeBasisOutput`: `candidates[]`(`card_id`·`title`·`summary`·`similarity`·`rejected`), `method`(`dense`·`dice`).
- `EvaluateAgentsOutput`: 기준값 정보, `events[]`(단계별 판정), `agents[]`(건수·최근 점·반복 유형), `trend[]`.
- 인수인계(`HandoverView`·`HandoverQuestion`)와 `GetRosterOutput`의 모양은 `dashboard-fixtures/`에 있다. 조직 변동·평가 샘플은 없다.

## 5. 오류 매핑 (`hr_client.unwrap`)

| 에이전트 결과 | HTTP | `error.code` |
|---|---|---|
| `rejected` / `service_disabled` | 503 | `SERVICE_DISABLED`(조회는 빈 값으로 계속) |
| `rejected` / `INVALID_INPUT` | 422 | `INVALID_INPUT` |
| `rejected` / 그 밖 | 403 | `UPSTREAM_REJECTED` |
| `canceled` | 504 | `UPSTREAM_TIMEOUT` |
| `failed` | 502 | `UPSTREAM_ERROR` |
| `completed` + `UNKNOWN_TEAM` | 422 | `INVALID_INPUT` |
| `completed` + `UNKNOWN_CARD`·`UNKNOWN_STEP`·`UNKNOWN_QUESTION`·`UNKNOWN_HANDOVER`·`UNKNOWN_CHANGE`·`UNKNOWN_MEMBER`·`UNKNOWN_LEAVE`·`UNKNOWN_AREA` | 404 | `NOT_FOUND` |
| `completed` + `CONFLICT`·`NOT_CANDIDATE`·`BAD_STATE`·`LOCKED`·`LOCK_LOST`·`EXPIRED`·`CANCELLED`·`HANDOVER_CLOSED`·`NOT_DRAFT`·`NOT_BASIS_CARD`·`LEDGER_CONFLICT`·`ROSTER_COUNT_MISMATCH`·`STALE`·`TEAM_HEADCOUNT_UNAVAILABLE`·`EXAMPLE_HEADCOUNT` | 409 | `CONFLICT` (메시지는 `output.message`) |
| `gate_*` | 409 | `NOT_EXECUTED` |

그 밖의 결과는 출력을 그대로 돌려준다.

## 6. 보류 큐(safety)와의 경계
- 완성도 미달 인수인계는 C라 safety 보류 큐에서 사람이 결정한다. 인수인계를 접어, 화면은 이 보류를 "담당 화면 없음(접힘)"으로 표시하고 기한이 지나면 자동 취소된다.
- 조직 변동·팀 예산 확정·휴가는 A라 보류 큐를 거치지 않는다. 사람 토큰으로 누르는 것이 승인이다.
