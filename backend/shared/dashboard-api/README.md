# dashboard-api
담당: 병환 · 포트: 8020
## 1. 역할
상담원 화면(ax-frontend `dashboard-web`)이 쓰는 API 서버. LLM 없이 코드로만 돈다.
- 문의·클레임·보상 큐는 support 에이전트(A2A skill), 주문·후기는 shop-api, KB는 memory, 집계는 공통 로그 저장소에서 받아 화면 형태로 돌려준다.
- 문의(`/conversations*`)는 목 모드가 아니면 support 에이전트 skill을 A2A로 부른다 (3단계, 아래 "문의 API 연결"). 나머지는 아직 목 데이터다.
- 현재(1~2단계)는 목 데이터로 읽기·쓰기 API를 연다. 쓰기는 목 모드에서 메모리 데이터만 바꾼다. 실제 연결 단계에서 승인·지급 계열은 support의 `execute()`를 거치도록 바꾼다.
## 2. 실행 방법
`docker compose -f infra/compose.yml up dashboard-api` / 목 모드: `DASHBOARD_MOCK=1`
목 모드가 아니면 문의·클레임·보상 큐·KPI 경로는 support를, 인수인계·조직 변동·에이전트 평가 경로는 hr을, 후보·결정 카드·중복 병합·해결 기록·계획 비교 경로는 아카이브(archive)를 부르고, 후기·집계(`/metrics`)·고객·KB·주문 경로는 `503 UPSTREAM_NOT_CONNECTED`를 돌려준다.
에이전트 토큰은 `DASHBOARD_API_TOKEN`, support 주소는 `AX_SUPPORT_URL`(기본 `http://support:8102`).
## 3. 입출력 계약
응답은 성공 `{data, meta}`, 실패 `{error: {code, message}}`. 모델은 `schemas.py`이고 OpenAPI는 `contracts/openapi/dashboard-api.json`으로 CI가 내보낸다.

토큰: 읽기·쓰기 모두 사람 토큰(로그인 세션·공용 토큰)이 있어야 한다(`auth.require_human`). 역할은 보지 않아서 일반회원 세션도 통과한다.
토큰 없이 열린 경로는 `auth.PUBLIC_ROUTES` 한 곳에만 적는다: `GET /health`, 로그인 전 화면이 쓰는
`GET /api/dashboard/auth/status`·`POST /api/dashboard/auth/login`·`GET /api/dashboard/auth/company`(설치된 회사 id·이름·사이트 주소만, `public_info.py`).
역할로 막는 것은 계정 관리(`/auth/accounts*`)와 연결 키 쓰기(`/connection-keys/issue·revoke` 운영자, `/connect·company·disconnect` 고객사 관리자)뿐이다.
회사 AI 설정(`/company-ai*`, `company_ai.py`)은 고객사 관리자 세션만, AI 연결 보기(`/ai-connection/status`·`/usage`)는 로그인한 회원 모두다(공용 토큰은 둘 다 403).

### 엔드포인트 (GET)
| 경로 (`/api/dashboard` 아래) | 옛 경로 (`/api/admin` 등) |
| --- | --- |
| `/health` | `/api/health` |
| `/users` | `/api/users` |
| `/metrics?days` | `/admin/dashboard?days` |
| `/kpis` | `/admin/kpi` |
| `/kb-chunks` | `/admin/kb` |
| `/conversations`, `/conversations/{id}` | `/admin/conversations`, `/admin/conversations/{id}` |
| `/orders?user_id&since&until`, `/orders/{order_no}` | `/admin/orders?user_id` (뒤의 기간·상세는 새로 생김) |
| `/claims?status`, `/claims/stats`, `/claims/{id}` | `/admin/claims...` |
| `/queue-entries` | `/admin/queue` |
| `/reviews` | `/admin/reviews` |

### 판매 서버 관리 읽기 중계 (GET만)
화면이 판매 서버(shop-api)를 직접 부르지 않게 정해 둔 경로만 대신 읽어요(`shop_relay.py`). 주소는 `agent_url("shop-api")`(회사 연결 → `AX_SHOP_API_URL` → 기본), 토큰은 서버 쪽 `SHOP_VIEWER_TOKEN`이에요. 응답은 판매 서버의 `{data, meta}` 그대로예요.
| 경로 (`/api/dashboard/shop` 아래) | 판매 서버 경로 |
| --- | --- |
| `/marketing/briefs?limit` | `/api/shop/admin/marketing/briefs` |
| `/marketing/outage-sns-drafts?limit&include_merged` | `/api/shop/admin/marketing/outage-sns-drafts` |
| `/banners` | `/api/shop/banners` |
| `/faults` | `/api/shop/admin/faults` (상태 읽기만, 넣기·빼기는 운영자 명령) |

오류: 연결 못 함 502 `UPSTREAM_UNAVAILABLE`, 시간 초과(10초) 504 `UPSTREAM_TIMEOUT`, 판매 서버가 토큰을 거절하면 503 `UPSTREAM_AUTH`, 토큰 미설정 503 `SHOP_VIEWER_TOKEN_NOT_SET`, 경로 없음 404 `UPSTREAM_NOT_FOUND`, 판매 서버 중계의 502·504는 상태·문장 그대로(`UPSTREAM_RELAY`), 그 밖은 502 `UPSTREAM_ERROR`.

### 주문 내역 (읽기 전용, #798)
상담 콘솔 "AI 처리 내역 > 주문 내역" 탭이 쓴다. 판매 서버(shop-api)의 주문을 그대로 맞춰 줄 뿐 쓰지 않는다(취소·환불은 클레임 흐름).
- `GET /orders?user_id&since&until`: 구매자의 주문, **최신순**. `since` 이상·`until` 미만(주문 시각, ISO 8601, 시간대 없으면 UTC)이고 둘 다 없으면 전체다. 잘못된 시각은 400 `INVALID_PERIOD`. 칸: `id`·`order_no`·`status`·`status_ko`·`title`에 `created_at`·`total_amount`(실제 결제 금액)·`refunded_amount`·`item_count`를 더했다(기존 칸 그대로).
- `GET /orders/{order_no}`: 주문 한 건(`items`·`payments`, 배송 시각들). 없는 주문은 404 `NOT_FOUND`. 구매자·쿠폰·결제·상품 ID는 싣지 않는다.
- 판매 서버가 주지 않은 값은 `null`이다(0·빈 문자열로 채우지 않는다). 판매 서버에 연결하지 못하면 빈 목록 대신 502 `UPSTREAM_UNAVAILABLE`이다.
- shop-api 목록은 페이지가 없어 구매자의 주문을 한 번에 다 읽는다(로컬 측정: 2,000건 약 0.5초, 5,000건 약 1.2초). 그래서 화면은 기본 최근 30일만 읽는다.

### 엔드포인트 (POST, 목 모드)
| 경로 (`/api/dashboard` 아래) | 동작 |
| --- | --- |
| `/conversations` | 새 문의 만들기 (201) |
| `/conversations/{id}/customer-messages`, `/agent-messages` | 메시지 추가 (201). 상담원 답변은 가드(환불 단정 문구)에 걸리면 422 `REPLY_BLOCKED` |
| `/conversations/{id}/check`, `/reject-draft`, `/summary`, `/status` | 답변 검사, 초안 거절, 요약, 상태 변경 |
| `/claims/{id}/approve`, `/reject`, `/receive`, `/inspection` | 클레임 처리. 상태가 맞지 않으면 409 `INVALID_STATE`. 안전 장치가 환불을 닫은 입고 클레임의 `/reject`는 종료이고 사유(`note`)가 필요하다 |
| `/claims/{id}/retry-refund` | 만료(`review_timeout`)로 닫힌 환불 다시 요청 (실제 모드만). 사람이 거절한 건은 409 `INVALID_STATE` |
| `/queue-entries/process` | 준비된 보상 큐 항목 지급 처리 |
| `/reviews/{id}/status` | 후기 노출·숨김 |

CORS 허용 출처는 `DASHBOARD_CORS_ORIGINS`(쉼표 구분, 기본 `http://localhost:3001,http://127.0.0.1:3001`)로 정한다.

### 문의 API 연결 (목 모드가 아닐 때)
| 경로 | support skill |
| --- | --- |
| GET `/conversations`, `/conversations/{id}` | `list_inquiries`, `get_inquiry` (가린 고객 메시지의 `text`는 비워서 준다). 옛 자료 표시 `legacy_intake`(기본 false)도 그대로 전한다 |
| GET `/conversations/by-ref/{context_id}` | `get_inquiry` (`context_id`로. 재무 기록의 `inquiry_ref`로 문의를 연다. 문의 번호는 다시 매겨질 수 있지만 이 값은 안 바뀐다. 없으면 404) |
| POST `/conversations/{id}/messages/{message_id}/original` | `reveal_original` (사람 토큰 필요, 연 사람이 내력에 남는다) |
| GET `/privacy/purge-preview?mode=customer_request\|expired[&inquiry_id=]` | `preview_data_purge` (읽기. 지워질 것과 보존 의무로 남을 것) |
| POST `/conversations/{id}/customer-data-purge` | `purge_customer_data` (사람 토큰 필요. 안전 관문이 사람에게 보류해 처음엔 409 NOT_EXECUTED, 승인 뒤 같은 버튼을 다시 누르면 집행) |
| (서버 안) 하루 한 번 | `purge_expired_inquiries` — 받은 지 3년이 지난 문의 원문 삭제(클레임이 이어진 문의는 5년까지 남김). support가 `SUPPORT_INQUIRY_RETENTION_APPLY=1`일 때만 지우고 아니면 건수만 센다. `DASHBOARD_RETENTION_SWEEP=off`로 끈다 |
| (서버 안) 하루 한 번 | `purge_expired_claims` — 클레임 기록 5년(팀 기준) 삭제. support가 `SUPPORT_CLAIM_RETENTION_APPLY=1`일 때만 지우고 아니면 건수만 센다 |
| GET `/support-chat`, `/support-chat/{id}` | `support_chat_list`, `support_chat_get` (직접 대화. 읽기에도 사람 토큰이 필요하다. 다른 사람 대화는 요약만, `restricted: true`) |
| POST `/support-chat` | `support_chat_send` (사람 토큰 필요. `{thread_id?, message}` → 말을 저장한 대화, `status: answering`이면 GET으로 다시 읽는다. 말한 사람은 토큰 이름, 말은 `untrusted`, 문의·클레임·후기 집계 숫자를 `context`로 넘긴다) |
| POST `/support-chat/{id}/close` | `support_chat_close` (사람 토큰 필요. 본인·담당·관리자) |
| POST `/conversations` | `create_inquiry` (제목·본문은 `untrusted`) |
| POST `/conversations/{id}/customer-messages` | `add_customer_message` |
| POST `/conversations/{id}/check` | `check_reply` |
| POST `/conversations/{id}/agent-messages` | `send_reply` (가드 차단이면 422 `REPLY_BLOCKED`) |
| POST `/conversations/{id}/reject-draft`, `/summary`, `/status` | `reject_draft`, `summarize_inquiry`, `set_inquiry_status` |
| POST `/conversations/{id}/receipt-analysis` | `analyze_receipt` (읽기). 본문 `images`(최대 4장, jpeg·png·webp, base64)·`receipt_text`는 `untrusted`로만 넘긴다. 글·사진이 모두 없으면 422, 주문이 없는 문의는 409 `NO_ORDER`. 목 모드는 501 |

요청마다 새 `ctx_ui_<hex>` 사건 ID(아래 "사건 ID")를 붙이고, 상태를 바꾸는 skill에는 `idempotency_key`(context_id + skill + 대상)를 붙인다. 오류 매핑: `not_found`→404, `not_executed_*`(보류·거부)→409 `NOT_EXECUTED`, 타임아웃→504 `UPSTREAM_TIMEOUT`, 거부→403 `UPSTREAM_REJECTED`, 그 밖의 실패→502 `UPSTREAM_ERROR`.
`POST /conversations`는 선택 필드 `customer_name`을 support에 넘긴다 (없으면 "고객 <user_id>"). 고객 목록(`/users`)은 shop-api 연결 전까지 목 전용이다.

### 클레임·보상 큐·KPI 연결 (목 모드가 아닐 때)
| 경로 | support skill |
| --- | --- |
| GET `/claims?status`, `/claims/stats`, `/claims/{id}` | `list_claims`, `claim_stats`, `get_claim` |
| GET `/queue-entries` | `claim_queue` |
| GET `/kpis` | `inquiry_overview` (`kpis`만 쓴다) |
| POST `/claims/{id}/approve`, `/reject`, `/retry-refund` | `decide_claim` (`approve`·`reject`·`retry_refund`, 메모는 `untrusted.note`) |
| POST `/claims/{id}/receive`, `/inspection` | `receive_return`, `inspect_return` |
| POST `/queue-entries/process` | `process_claim_queue` (`refund_request`로 지급, 안전 관문 기준표 검사) |
| GET `/customers/at-risk?min_level&limit` | `list_at_risk_customers` (고객관리 탭. `data`는 `items`, `meta.total`은 자르기 전 전체 수) |
| GET `/customers/{buyer_id}/signals` | `customer_signals` (위험 신호·이유별 점수·권장 조치) |
| GET `/conversations/{id}/compensation-suggestion` | `suggest_compensation` (읽기. 승인은 사람이 하고 요청은 따로 보낸다) |
| GET `/conversations/{id}/payment-diagnosis` | `diagnose_payment` (읽기) |
| GET `/inquiry-surge` | `detect_inquiry_surge` |
| GET `/incident-compensation` | `list_incident_compensation` (읽기. 사건별로 보상 쿠폰을 받은 고객, `incident_id`로 한 사건만) |
| GET `/change-proposals` | `propose_change_requests` (읽기. 급증에서 만든 변경 요청안, 보내지 않는다) |
| POST `/change-proposals/send` | `request_change` (쓰기, 사람 토큰. 상담원이 고른 제안을 기획에 보낸다. 같은 제목·근거는 호출 사이에 변하지 않는 키로 한 번만 처리. 기획이 요청을 받지 않으면 409 `PLANNING_REFUSED`) |
| POST `/change-proposals/decline` | `decline_change_proposal` (쓰기, 사람 토큰. 보내지 않기로 한 이유 기록. 결정한 사람은 토큰에서 채우고 기획으로는 아무것도 보내지 않는다) |
| GET `/change-requests?inquiry_id&status` | `list_change_requests` (`items`) |

고객관리 탭의 위 경로는 모두 읽기다(읽기도 사람 토큰이 필요하다). 응답은 support 출력을 그대로 둔다 (위험 단계·보상 후보는 코드가 사실에서 낸 값이다). 목 모드 값은 `mock_customers.py`에 있다.

support 출력은 `claim_mapping.py`에서 화면 모델로 바꾼다 (값을 지어내지 않고, support에 없는 값은 비우거나 0).
- 상태: support의 `approved`(승인됐고 지급 대기)는 화면에 없어서 `return_received`("입고 완료·처리 대기")로 보낸다. 상태 필터는 변환 뒤에 건다.
- 검수 값: 화면 `ok`·`mismatch`·`pending` ↔ support `pass`·`fail`·`partial`·없음 (`mismatch` 요청은 `fail`로 보낸다, 모르는 값은 422).
- 규칙·공제 코드와 감사 액션 이름은 화면 라벨 표(`RULE_KO`, `AUDIT_KO`)의 키에 맞춘다 (대응이 없는 코드는 그대로 둔다).
- 거절된 클레임은 환불 예정액·적립금을 0으로 보낸다.
- support 클레임의 `order_id`·`order_item_id`·`buyer_id`는 문자열이다. 화면 모델은 주문·품목 ID를 숫자 또는 문자열로 받고, `user_id`는 `buyer_id`가 `buy_<4자리>`일 때만 그 숫자로 채운다(아니면 비움, `claim_mapping.buyer_id_for`가 반대 방향: 1 → `buy_0001`).
- 비어 있는 값: `description`(고객 원문은 저장하지 않는다), `tracking`, `compensation`(보상 쿠폰은 `request_compensation`), `hold_reason`.
- 지급 연동이 막힌 항목(안전 관문 보류·거부)은 `process` 결과에서 `held`와 `ON_HOLD` 이유로 보인다. 같은 큐를 다시 처리해도 지급 요청(`refund_request`)의 키는 support가 클레임을 접수한 사건 기준으로 고정하므로(`<claim.context_id>:refund_request:claim:<id>`), 보류 중인 건이나 승인된 보류 건을 다시 처리하면 같은 판정이 이어지고 중복 지급되지 않는다. dashboard-api 호출마다 새 `ctx_ui_`를 붙여도 상관없다.

### 판매자 정산 (고객지원)
판매자 정산(정산금 계산 · 지급 승인 요청 · 묶음 상태 · 지급 기한 점검)은 고객지원(support, claims 서비스)이 한다. 재무는 결과를 받아 보여 주기만 한다. 화면은 고객지원 > 판매자 정산(`/settlements`). 코드는 `settlements.py`.

| 경로 (`/api/dashboard` 아래) | support skill |
| --- | --- |
| GET `/settlements?period=YYYY-Www` | `seller_settlement` (생략하면 지난주). 판매자별 내역서·묶음 상태 |
| GET `/settlements/deadlines` | `seller_settlement_deadlines` (판매 대금 지급 기한 점검) |
| POST `/settlements/batch` `{period}` | `request_seller_settlement` (사람 토큰 필요. `requested_by`는 토큰의 이름, 본문에서 받지 않는다). 보류 없는 판매자를 묶어 `execute("confirm_settlement")`로 지급 승인을 요청하고 안전 장치가 항상 사람에게 보류한다. 응답 `data`는 `{settlement, requested}`, 같은 주를 이미 요청했으면 `requested: false`. 평소에는 고객지원 AI가 지급일이 된 주를 스스로 요청하고(`requested_by: support-ai`), 승인은 고객지원 담당이 보류 큐에서 한다 |

- `data`는 support 출력에서 `meta`를 뺀 것이고, support `meta`(수집 시각·출처·받지 못한 값)는 응답 `meta`에 합친다.
- 오류: `invalid_input`→400 `INVALID_INPUT`, `nothing_to_settle`→409 `NOTHING_TO_SETTLE`, `period_not_closed`(기간이 아직 끝나지 않은 주)→409 `PERIOD_NOT_CLOSED`, `orders_partial`(판매 서버 주문 일부를 못 읽음)→503 `ORDERS_PARTIAL`, `safety_unavailable`→503 `SAFETY_UNAVAILABLE`(지급 기록 없음). support가 꺼져 있으면 빈 표 대신 503 `SERVICE_DISABLED`(정산할 판매자가 없다고 지어내지 않는다).
- 목 데이터는 없다. 목 모드에서도 support를 부른다.
- 감사 기록의 `agent_override`(상담원 승인) 라벨은 화면 표기에 맞춘 이름이다. `claim_stats.agent_overrides`는 자동 판정을 뒤집는 경우만 세는데 지금은 자동 판정을 바꿀 수 없어 항상 0이다.

### 인사·아카이브 경로: 지금 상태 (2026-11-28)
- 2026-11-16부터 카드 경로는 **아카이브 AI**를 부른다(`archive_client.py`, 받는 서비스 `decisions` 8114). 인사 경로는 `hr_client.py`다. 아래 "인사 탭" 표의 후보 카드·`/hr-activity`·`/plan-checks`도 지금은 아카이브가 받는다.
- 인수인계는 2026-11-04에 화면에서 접었고 `handover` 서비스를 띄우지 않는다. 꺼져 있는 동안 인수인계 조회는 빈 값, 답변 쓰기는 503이다.

| 경로 (`/api/dashboard` 아래) | 받는 skill |
| --- | --- |
| GET `/candidate-cards`, GET `/decision-cards`, POST `/candidate-cards/{card_id}/decision` | 아카이브 `list_candidate_cards`·`list_cards`·`decide_candidate_card` |
| GET `/duplicate-groups`, POST `/duplicate-groups/{group_id}/decision`, POST `/cards/{card_id}/restore-merge` | 아카이브 `list_duplicate_groups`·`decide_duplicate_group`·`restore_merged_card` |
| POST `/incidents/{context_id}/resolution`, GET `/hr-activity/{context_id}`, POST `/plan-checks` | 아카이브 `record_resolution`·`get_audit_timeline`·`check_plan` |
| GET·POST `/org-changes`, POST `/org-changes/basis`·`/parse`·`/{id}/decision`, GET `/org-changes/{id}/description`, POST `/org-roster/complete`, GET `/org-headcount`, POST `/org-budget/{month}/confirm` | 인사 조직 변동 skill (`domains/hr/README.md`). 목 모드는 501 |
| GET `/agent-evaluation`, GET `/agent-diagnosis-notes` | 인사 `evaluate_agents`, 각 서비스가 받은 총괄 진단 모음 |

### 인사 탭: 인수인계·후보 카드
형식은 모두 계약 `ax_contracts.schemas.hr`를 그대로 쓴다. 목 모드(`DASHBOARD_MOCK=1`)는 메모리 데이터로, 아니면 hr 에이전트 skill을 A2A로 부른다(`hr_client.py`, 요청자 `dashboard-api`, `deadline` 30초). hr 화면 계약 문서는 `docs/notes/hr/dashboard-api-contract.md`다.
| 경로 (`/api/dashboard` 아래) | hr skill | 응답 `data` |
| --- | --- | --- |
| GET `/handovers?status&area` | `list_handovers` | `HandoverView[]` (인계자·후임·영역·사유·완성도·항목·`open_questions`) |
| GET `/handovers/{handover_id}` | `list_handovers`에서 찾음 (단건 skill 없음) | `HandoverView`, 없으면 404 |
| GET `/handover-questions?assignee_id&handover_id` | `list_open_questions` | 답을 기다리는 `HandoverQuestion[]` (각 질문에 `context_id`) |
| POST `/handover-questions/{question_id}/answer` | `answer_handover_question` | 본문 `HandoverAnswerRequest`(`question_id`, `answer`, `idempotency_key`) → `AnswerHandoverQuestionOutput` |
| GET `/candidate-cards?area` | `list_candidate_cards` | 후보 `Card[]` (`candidate: true`, `confidence` low·mid·high) |
| POST `/candidate-cards/{card_id}/decision` | `decide_candidate_card` | 본문 `{decision: approve|reject, note?}` → `{card_id, status: active|retired}` |
| GET `/onboardings?member_id&area` | **폐기 예정** — 항상 빈 목록 (hr에서 기능을 뺐다, #374). hr을 부르지 않는다 |
| POST `/onboardings/{onboarding_id}/steps/{step_id}` | **폐기 예정** — 항상 410 `ENDPOINT_RETIRED` (본문 `{done}`은 받지만 쓰지 않는다) |
| GET `/assignment-changes?status&area&member_id` | **폐기 예정** — 항상 빈 목록 |
| GET `/roster?area` | `get_roster` | `GetRosterOutput` 한 개 (`entries`, `gap_areas`, `collected_at`). 개인 정보 없음 |
| GET `/hr-activity/{context_id}` | `get_audit_timeline` | `AuditEntry[]` (hr이 한 일, 시간순) |
| POST `/plan-checks` | `check_plan` | 본문 `{draft: {title, summary, area, kind}}` → `CheckPlanOutput` (읽기, 저장 안 함) |
- 답변은 질문이 속한 사건의 `context_id`(질문 목록에서 받은 값)를 그대로 `meta.context_id`로 보낸다. 새로 만들지 않는다. 그래서 hr 감사 기록이 그 사건으로 모인다. 이미 답해서 대기 목록에서 빠진 질문(같은 답의 재전송)은 사건을 알 수 없어 새 `ctx_ui_`로 보내고, hr이 질문 ID로 찾아 한 번만 반영한다. 멱등 키는 본문의 `idempotency_key`다.
- 같은 답을 다시 보내면 한 번만 반영되고 성공한다. **다른 답**을 다시 보내면 409 `CONFLICT`다. 없는 질문·카드·인수인계는 404 `NOT_FOUND`, 본문 오류(빈 답변·빈 키·경로와 다른 `question_id`·모르는 결정 값)는 422다.
- 후보 카드: 같은 결정을 다시 하면 성공하고 반대 결정이면 409 `CONFLICT`다. 실행은 hr이 `decide_candidate_card`(A)로 한다. 대시보드는 hr skill만 부르고 직접 `execute()`하지 않는다. 승인 권한 규칙은 아직 없다(누구나 호출 가능, 정하면 여기서 막는다).
- hr 결과를 오류로 바꾸는 표(`hr_client.unwrap`): `rejected/INVALID_INPUT` 422, 그 밖의 `rejected` 403 `UPSTREAM_REJECTED`, `UNKNOWN_*` 404 `NOT_FOUND`, `CONFLICT`·`NOT_CANDIDATE`·`HANDOVER_CLOSED` 등 409 `CONFLICT`, `gate_*` 409 `NOT_EXECUTED`, `failed` 502 `UPSTREAM_ERROR`, `canceled` 504 `UPSTREAM_TIMEOUT`. `input-required`(사람 입력 대기)는 오류가 아니라 출력 그대로다.
- 목과 실제는 같은 모양이다. 예전 목의 `StartHandoverOutput`(`gap_count`, `questions`)은 hr 화면 계약의 `HandoverView`(`open_questions`)로 바뀌었다. 화면 타입을 다시 만들어야 한다.
- 완성도·진행률 같은 숫자는 hr이 계산한 값이다 (목은 코드가 계산: 완성도 = (항목 수 - 빈 자리) / 항목 수).
- 답변 문장은 사람이 쓴 내부 입력이라 계약대로 `input`으로 보낸다. 화면은 텍스트로만 표시해야 한다.
- 계획 비교의 `draft`는 화면에서 사람이 쓴 요약이라 `input`으로 보낸다 (`untrusted` 비움). 온보딩·발령 세 경로는 hr에서 기능을 빼면서 폐기 예정이 되었다(#374, #377). 경로를 지우면 깨지는 변경(`contracts-compat`)이라 응답만 바꿔 두었고(빈 목록·410), 프론트(인사 화면)가 쓰지 않게 된 뒤 따로 지운다.
- 목 모드 데이터는 `mock_handover.py`(인수인계·후보 카드)와 `mock_hr.py`(명부·감사·계획 비교)에 있다. 목의 진행률은 hr과 같은 규칙(완료한 단계 / 전체 단계)으로 코드가 센다.

### 소통 탭: 부서 간 A2A 대화
| 경로 (`/api/dashboard` 아래) | 응답 `data` |
| --- | --- |
| GET `/communications?dept&context_id&include_events` | 한 줄(`CommunicationLine`)의 배열, 시간 오름차순. `meta.total`, `meta.truncated`. 기본은 A2A 요청·응답(`kind="message"`)만이고, `include_events=true`면 발행된 이벤트 줄(`kind="event"`, `event_type`만, 내용 없음)도 시간순으로 섞어 준다. 이벤트 줄은 발행한 부서가 공통 로그에 `event_published`를 남겨야 보인다 (고객지원은 남긴다) |
- 읽기는 공통 로그 읽기 조회(`CommonLogQuery`/`CommonLogResult`)만 쓴다. 쓰는 쪽은 agent-template이 A2A 요청·응답을 자동 기록한다(#249). 읽는 곳은 `AX_COMMON_LOG_DB`(compose의 공유 볼륨, #271) SQLite 파일이고, 그 값이 없으면 목 모드가 아닐 때 503 `UPSTREAM_NOT_CONNECTED`다.
- 한 줄에는 코드가 만든 필드만 담는다: `from_agent` → `to_agent`, `skill`, `outcome`(`completed`·`rejected`·`failed`·`held`·`needs_human`·`in_progress`), `occurred_at`, `context_id`, `execution_id`. `payload`와 고객 원문은 넣지 않는다. `execution_id`로 안전 레이어 결정과 이어 "보류·거부"를 한 줄에 보여 줄 수 있다.
- `dept`는 그 부서가 보냈거나 받은 줄만, `context_id`는 같은 사건끼리 묶어 본다. `dept`는 에이전트 이름(`support`·`marketing`·`hr`·`data`·`finance`·`orchestrator`·`safety`·`planning`)이고, DejaFix 어댑터는 팀 기준 이름 `dejafix`(또는 `infra-dejafix`)와 에이전트 이름 `infra` 중 무엇으로 보내도 같은 줄을 돌려준다. 응답의 `from_agent`·`to_agent`는 에이전트 이름 그대로라 DejaFix는 `infra`로 나온다. 방향은 요청(`request_received`)이면 요청자 → 받은 쪽, 결과·결정이면 기록한 쪽 → 요청자다. 이벤트 발행·기억 참조는 부서 간 대화가 아니라서 뺀다. 이관 큐로 넘긴 건(`escalated`)은 `needs_human`으로 보인다.

### AI 대화방: 총괄 사건·안전 관문 기록 (읽기 전용 중계)
| 경로 (`/api/dashboard` 아래) | 원본 | 응답 `data` |
| --- | --- | --- |
| GET `/incidents` | 총괄 `GET /api/incidents` | 사건 배열 (단계·이벤트·`pending_holds`) |
| GET `/incidents/{context_id}` | 총괄 `GET /api/incidents/{id}` | 사건 하나, 없으면 404 |
| GET `/executions?context_id` | 안전 관문 `GET /api/safety/executions` | 실행 기록 배열 |
- 브라우저가 총괄·안전 관문을 직접 부르지 않게 하는 경로다 (이슈 #255, ax-frontend #18). 읽기 전용이라 상위로는 GET만 나가고, 사람 결정은 여기서 만들지 않는다 (안전 관문 보류 큐 결정 경로 사용).
- 총괄 응답은 그대로 중계하되 `untrusted` 키는 중첩된 곳까지 지운다. 안전 관문 기록은 화면에 필요한 필드만 남긴다: `execution_id`, `created_at`, `request`(`action`·`requester`·`context_id`), `decision`(`grade`·`status`·`computed_amount`·`threshold_version`·`verifier`·`hold_reason`·`review_id`·`result_ref`). 요청의 `params`·`evidence`·멱등 키·`report`·고객 정보는 넘기지 않는다. 금액은 안전 레이어가 계산한 `computed_amount`뿐이다.
- 주소는 `AX_ORCHESTRATOR_URL`·`AX_SAFETY_URL`(기본 `http://<이름>:<포트>`). 연결 실패는 502 `UPSTREAM_ERROR`, 시간 초과는 504 `UPSTREAM_TIMEOUT`, 원본 형식이 다르면 502다.
- 목 모드는 샘플 사건 1개(보류 대기 포함)와 실행 기록 2개를 돌려준다. `/communications`와 같은 `{data, meta}` 봉투다.

### 사건 ID (`context_id`)
모든 요청에는 사건 단위 `context_id`가 필요하다. 화면(상담원) 호출은 요청마다 새 `ctx_ui_<hex>`를 붙인다 (`support_client.UI_CONTEXT_PREFIX`, 한 곳).
- 계약에 정해진 접두사는 흉내 내지 않는다: `ctx_inc_`(통합 에이전트 발급), `ctx_req_`(기획 발급 — 같은 변경 요청을 여러 부서가 보내면 하나로 묶는 번호표), `ctx_ntc_`, `ctx_cmp_`(마케팅 발급). 예전에는 화면 호출에 `ctx_req_`를 붙였는데, 기획이 발급하는 변경 요청 번호와 같은 모양이라 헷갈릴 수 있어 바꿨다.
- **임시 값이다.** 화면 호출용 접두사는 계약 `ContextPrefix`와 `docs/agent-common.md`에 아직 없다 (요청 이슈 참고). 정해지면 상수만 바꾼다.
- 이미 사건이 있는 대상(인수인계 질문, 클레임 지급 등)은 그 사건의 `context_id`를 그대로 쓴다.

### 근무 상태·휴가 (AI 사무실 머리 위 표시)

끄는 스위치: `DASHBOARD_PRESENCE_ENABLED`. **기본 꺼짐**이고 `1`일 때만 켠다(끄면 아래 두 경로가 404 `PRESENCE_DISABLED`). 251은 시범 팀만 켠다.

| 경로 | 하는 일 |
| --- | --- |
| `GET /api/dashboard/presence?area=` | 담당별 상태 코드(`working`·`off_shift`·`on_leave`)와 휴가 기간·입력자(`leaves`). 사람 토큰이 필요하다(없으면 401) |
| `POST /api/dashboard/presence/leaves` | 휴가 기간 기록(사람 토큰 필요, 입력자는 토큰의 이름). 사유·종류는 받지 않는다(보내면 422) |
| `POST /api/dashboard/presence/leaves/{leave_id}/cancel` | 휴가 취소(사람 토큰 필요). 지우지 않고 취소한 사람(토큰의 이름)·시각만 남긴다. 이미 취소된 기록은 성공, 없는 ID는 404. 수정은 취소 + 새 기록 |

사람별 로그인이 생기기 전까지 "관리자"는 사람 토큰을 가진 요청이다. 토큰이 공용이면 누구 것인지 가려지지 않으므로, 사람별 로그인이 들어오면 상세·기록을 인사 지정자로 좁힌다.

### 오피스 단톡방 대화 목록 (모두에게 보이는 대화)

AI 오피스 단톡방·AI 대화방 전체 대화방에서 부서 AI에게 건 대화는 모두에게 보인다. 1:1 직접 대화는 여기에 올리지 않는다(브라우저에만 기억, 비공개). 원문은 각 부서 대화 창구(`/<부서>-chat`)에 있고, 여기는 "어느 부서의 어느 대화를 누가 걸었는지"와 마지막으로 보낸 시각만 둔다 (`office_room.py`).

| 경로 | 하는 일 |
| --- | --- |
| `GET /api/dashboard/office-room?hours=&room=` | 최근 `hours`시간(기본 24, 1~168) 안에 말이 오간 대화. 최근 것이 먼저, 최대 200줄. `room`(선택)을 주면 그 방 대화만. 부서 AI를 부르지 않아 공통 로그에 줄이 쌓이지 않는다 |
| `POST /api/dashboard/office-room` | `{agent, thread_id, from_id, from_name, room_id?}`. 단톡방에서 보낼 때마다 화면이 올린다(사람 토큰 필요). 같은 대화면 `updated_at`만 바뀐다 |

- 방(`room_id`, 1~64자): 전체 대화방은 `all`(기본값), 장애·이슈 방은 총괄 사건 `context_id`. 같은 대화를 다른 방으로 다시 올려도 처음 방 그대로다. 응답 줄마다 `room_id`가 있다.
- `room_id` 칸이 없는 예전 파일은 열 때 칸을 붙이고(있던 대화는 `all`), 이미 있으면 그대로 연다.

- 보낸 사람(`from_id`·`from_name`)은 화면 로그인 계정이다. 화면이 공용 사람 토큰을 같이 쓰므로 토큰으로는 사람을 가르지 못한다.
- 화면은 4초마다 목록을 읽고, 새로 오르거나 시각이 바뀐 대화와 답을 기다리는 대화만 부서 창구에서 다시 읽는다.
- 저장: `AX_OFFICE_ROOM_DB`(run_all은 `.data/office_room.db`). 비어 있으면 메모리(다시 켜면 사라진다).

### 장애 확정 원인 (사람이 적는 기록)

장애 상세(`/infra/{id}`)의 원인 후보는 DejaFix AI의 추정이다. 사람이 실제 원인을 적어 저장하는 기록은 여기(AXcellent)에 두고 DejaFix에는 쓰지 않는다 (`incident_causes.py`).

| 경로 | 하는 일 |
| --- | --- |
| `GET /api/dashboard/incidents/{incident_id}/cause` | 지금 확정 원인(`confirmed`, 없으면 null)과 바뀐 기록(`history`, 최근 것부터 최대 20줄). 사람 토큰 |
| `POST /api/dashboard/incidents/{incident_id}/cause` | `{text, from_rank?}`. 로그인 세션만(저장한 사람 이름·시각을 남긴다. 공용 토큰 403). 다시 저장하면 지금 것을 바꾸고 앞의 것은 `history`로 남긴다. `text`는 앞뒤 공백을 떼고 1~1000자, `from_rank` 1~20 |

- 회사: 로그인 세션의 회사(세션이 없으면 캣북스). 같은 장애 번호라도 회사마다 따로 저장하고 다른 회사 기록은 읽지도 덮지도 않는다.
- 사람이 화면에서 남기는 기록이라 `execute()`(AI 상태 변경 관문)를 거치지 않는다. AI가 이 값을 쓰는 경로는 없다.
- 저장: `AX_INCIDENT_CAUSES_DB`(run_all은 `.data/incident_causes.db`). 비어 있으면 메모리(다시 켜면 사라진다).

### 사이트 변환기 (`/site-adapter`)

AXcellent 규격(shop-api)이 아닌 고객사 자기 API를 AI들이 shop-api처럼 쓰게 바꿔 준다.
설계: `docs/superpowers/specs/2026-11-18-site-adapter-design.md`.

- 켜기: 화면 시스템 관리 › 회사 연결 › 다른 형식 API(아래 설정 API). 손으로는 회사 연결 파일에
  `"kind": "adapter", "adapter": {"base_url": "<고객사 API 주소>"}`.
  그러면 `agent_url("shop-api")`가 `<dashboard-api>/site-adapter`가 된다(재시작 없음).
- 짝 파일: `<AX_SITE_ADAPTER_DIR>/mapping.json`(기본 `backend/.data/site_adapter/`). 항목 식은
  점 경로·`sum:a,b`·`const:값`. 예시: `tests/site_adapter/fixtures/nubi_mapping.json`(누비투어).
- 키: 화면에서 넣은 키(`<AX_SITE_ADAPTER_DIR>/token`, 없으면 `.env`의 `AX_SITE_API_TOKEN`)를
  짝 파일의 `auth_header`·`auth_scheme`으로 보낸다. 응답·로그에 넣지 않는다.
- 페이지 상한 `AX_SITE_ADAPTER_MAX_PAGES`(기본 50). 닿으면 일부만 주지 않고 503 `UPSTREAM_TRUNCATED`.
- 같은 자원은 `AX_SITE_ADAPTER_CACHE_SECONDS`(기본 30초) 동안 다시 받지 않는다(호출하는 쪽이 쪽마다 다시 부른다).
- 읽기는 shop-api처럼 토큰 없이 받는다(사내망 전용). 화면 직접 조회(live_views)가 토큰 없이 부르기 때문이다.

| 주소 | 하는 일 |
| --- | --- |
| `GET /health`, `/api/shop/orders`, `/orders/{id}`, `/products`, `/categories`, `/users`, `/sales-summary`, `/sales-export`, `/customers-export` | 고객사 API를 짝대로 읽어 shop-api 모양으로 |
| `GET` 실패 주문·유입 주문·지표·판매자·쿠폰·배너·장애 주입·결제 버전·총괄·마케팅 중계·접수 보조 목록 | 사이트에 없는 자료: 같은 모양의 빈 값 (`meta.source = "site_adapter"`) |
| `POST /api/shop/admin/{inquiries\|claims\|ideas\|returns}/.../{synced\|failed\|view\|feedback-synced\|gone\|retry}` | 고객지원 접수 동기화: `bookkeeping.jsonl`에 기록만. 에이전트 토큰 또는 `AX_SHOP_CLIENT_KEYS` 키 |
| 그 밖 | 404 `NOT_MAPPED` (환불·쿠폰·배너 쓰기와 문의·신청 읽기는 다음 PR) |

판매 기록 내보내기(`/sales-export`)는 변화 감지기·데이터 수집기가 이어 읽는다.
- 커서는 마지막으로 준 `(updated_at, order_id)`(`<시각>|<주문 번호>`). 중간 주문이 바뀌어도 빠지거나 두 번 나오지 않고, 바뀐 주문은 뒤에 다시 나온다. 예전 순번 커서(숫자)는 처음부터, 그 밖의 모양은 422
- 이어 읽을 때 커서 시각 2분 전을 고객사 `updated_since`(짝의 `paging.since_param`)로 넘겨 바뀐 것만 받는다
- 짝 `orders.fields`에 칸이 있을 때만 채운다(지어내지 않는다): `refunded_amount`(→ 환불 한 줄, `refund_id` 없음, 시각은 `refunded_at` 칸 또는 주문 `updated_at`), `cancel_reason_code`(+ `values` 값 표로 `buyer`·`seller`·`system`, 취소 주문에만), 상태 값 표가 `payment_failed`로 옮긴 주문은 `payment_status=failed`

오류: 짝 없음·연결 아님 503 `NOT_CONFIGURED`, 짝이 응답과 안 맞음 502 `MAPPING_BROKEN`,
고객사 키 거부 503 `UPSTREAM_AUTH`, 고객사 응답 없음·5xx 503 `UPSTREAM_UNAVAILABLE`.

설정 API (`/api/dashboard/site-adapter`, 읽기·쓰기 모두 사람 토큰. `site_adapter/setup.py`):

| 주소 | 하는 일 |
| --- | --- |
| `GET` | 짝이 있는지·짝·키를 넣었는지(값은 안 줌)·회사 연결 |
| `POST /propose` | 주소·키로 둘러보기. `openapi.json`의 GET 목록 경로, 주문·상품 경로를 주면 첫 쪽으로 짝 제안(규칙만, `propose.py`) |
| `PUT` | 빈 칸이 없고(422 `MAPPING_INCOMPLETE`) 첫 쪽이 실제로 바뀌면(422 `MAPPING_BROKEN`) 짝·키를 쓰고 회사 연결을 `kind=adapter`로 저장 |

회사 연결 모드 전환은 종류를 그대로 두고, 다른 형식 API를 다시 켤 때는 저장한 짝으로 다시 확인한다.

### 변화 감지기 (`change_detector.py`, 기본 꺼짐)

고객사 판매 기록(`GET /api/shop/sales-export`)을 주기적으로 읽어, 바뀐 것만 `payment.refunded`·`order.cancelled` 이벤트로 만든다(설계: `docs/superpowers/specs/2026-11-19-customer-change-polling-design.md`). 캣북스(shop-api 직결)와 사이트 변환기 고객사를 읽는다(변환기 고객사는 주문 상세로 결제 id를 찾지 않고 `pay_of_<주문>` 규칙).

| 설정 | 기본 | 뜻 |
| --- | --- | --- |
| `AX_CHANGE_DETECTOR_SECONDS` | 비움(꺼짐) | 주기(초). 0·비움이면 돌지 않음, 최소 30 |
| `AX_CHANGE_DETECTOR_PUBLISH` | 비움(그림자) | `1`이면 버스에 넣음. 그 밖은 "내보냈을 이벤트"만 상태 파일·로그에 |
| `AX_CHANGE_DETECTOR_DIR` | `backend/.data/change_detector/` | 상태 파일(커서·직전 상태 표·마지막 오류) |
| `AX_CHANGE_DETECTOR_MAX_CALLS` | 30 | 한 회차 판매 서버 호출 상한 |

- 처음 켤 때는 상태 표만 채우고 이벤트를 내보내지 않는다. 회사 연결이 바뀌어도 같다
- `event_id`는 변화 내용으로 정한다(`chg:<회사>:payment.refunded:<주문>:<환불>`, `chg:<회사>:order.cancelled:<주문>`)
- 취소 사유(`cancel_reason_code`)가 없는 취소는 이벤트를 만들지 않고 건수만 센다
- 판매 서버에는 dashboard-api 토큰을 붙인다. 캣북스 `sales-export`가 이 토큰을 받아야 한다
- 회사별: 한 주기에 캣북스와 회사 연결이 켜진 다른 회사를 차례로 읽는다. 다른 회사는 그 회사 변환기(`/site-adapter/<회사>`)를 부르는 회사 머리글과 함께 읽고, 상태 파일(`state.<회사>.json`)·이벤트 회사 값을 따로 둔다. 캣북스는 예전 그대로(`state.json`). 한 회사가 실패해도 다른 회사는 돈다
- 상태: `GET /api/dashboard/change-detector/status` (사람 토큰). 캣북스 칸은 맨 위, 회사별은 `companies`

## 4. 의존
ax-contracts, ax-agent-template
## 5. 하지 않는 것
- 다른 서비스 DB를 직접 읽지 않는다. 판매 사이트 환불·쿠폰 API를 직접 호출하지 않는다.
- LLM을 직접 호출하지 않는다 (답변 초안·가드·요약은 support 에이전트).

## 사람 토큰 (#295, 읽기까지: 보안 점검 2차)

`/api/dashboard/*`는 읽기(GET)·쓰기 모두 `Authorization: Bearer <사람 토큰>`이 있어야 한다(`auth.py`의 `require_human`). 판매 서버 관리 중계(`/shop/*`, 서버 쪽 열람 토큰으로 읽어 준다)·도구 연결·연결 키처럼 8020에 닿기만 하면 읽히면 안 되는 경로가 있어서다. 저장하지 않는 판정(`POST /plan-checks`, `/org-changes/basis`, `/org-changes/parse`)도 같다.

- 토큰 없이 열린 것: 상태 확인 `GET /health`, CORS 사전 확인(OPTIONS).
- 각자 따로 확인하는 것(이 규칙 밖): 에이전트가 넣는 할 일함 `POST /api/dashboard/handoffs`(에이전트 토큰), 알림 받는 주소 `POST /api/dashboard/events`(회사 키), 사이트 변환기 `/site-adapter/*`(AI들의 shop-api 자리).
- 사람별 로그인 토큰(`docs/superpowers/specs/2026-11-19-human-session-tokens-design.md`)이 오면 `human_from_authorization` 안의 검사만 바뀐다.

- 토큰: `DASHBOARD_HUMAN_TOKENS="이름:토큰,이름:토큰"` (없으면 `SAFETY_HUMAN_TOKENS`). 화면은 안전 관문과 같은 `VITE_SAFETY_HUMAN_TOKEN`을 보내면 된다.
- 목 모드에서는 `human:<이름>`도 받는다. 에이전트 토큰(`mock:`)은 항상 거부한다.
- 실패는 `{error: {code, message}}`: 토큰 없음 401 `AUTH_REQUIRED`, 에이전트 토큰 403 `HUMAN_TOKEN_REQUIRED`, 모르는 토큰 403 `HUMAN_TOKEN_INVALID`.
- 토큰이 설정되지 않았고 목 모드도 아니면 읽기·쓰기 모두 거부된다 (fail-closed).
- 직접 대화(`/support-chat`)도 읽기에 사람 토큰이 필요하다 (없으면 401, 모르는 토큰이면 403). 다른 사람 대화는 `messages: []` + `summary` + `restricted: true`로만 오고 거기에 쓰면 403이다. 다른 사람 대화의 요약(제목·메시지 수·시각·결과)은 로그인한 사람 모두 보고, 원문은 본인만 본다(관리자는 일이 생긴 대화만). 고객지원에는 따로 지정하는 담당자가 없다(예진님 2026-11-09, 예전 `staff`·`SUPPORT_CHAT_STAFF`는 없어졌다). 관리자는 에이전트 토큰 명부의 `admin` 토큰이다. 지금은 모든 요청이 같은 사람("공용")이라 서버가 사람별로 가를 수 없다.
- 확인한 사람 이름은 요청마다 `request.state.human`에 담긴다 (A2A 요청자는 여전히 서비스 토큰).

## 계정·로그인 (사람별 토큰 1단계)

설계: `docs/superpowers/specs/2026-11-19-human-session-tokens-design.md`. 코드는 `accounts.py`, 토큰 검사는 공용 `ax_agent_template.human_auth`.

- `POST /api/dashboard/auth/login` {email, password} → {token, expires_at, account}. 세션 토큰 `axs1.…`는 12시간. 같은 이메일로 5번 연속 틀리면 15분 막힘(429 `LOGIN_LOCKED`)
- `POST /auth/logout`, `GET /auth/me` (세션 토큰). `GET /auth/accounts`(운영자), `POST /auth/accounts`(운영자는 모든 역할, 고객사 관리자는 일반회원만)
- `GET /auth/status` → {login_enabled}. 화면이 서버 로그인과 데모 로그인(꺼져 있을 때) 중 무엇을 쓸지 고른다. 토큰 없이 연다
- 연결 키(`/connection-keys`): 세션 토큰이면 역할을 본다. 발급·폐기는 운영자, 연결·회사 정보·끊기는 고객사 관리자. 공용 토큰은 지금처럼 통과
- 세션 토큰은 쓰기 사람 토큰 자리에도 그대로 쓴다(기록 이름 = 계정 이름). 공용 사람 토큰도 계속 받는다
- 환경변수: `AX_SESSION_SECRET`(서명 키, 32자 이상. 없으면 로그인 꺼짐 503 `LOGIN_DISABLED`), `AX_BOOTSTRAP_ADMIN="이메일:초기 비밀번호"`(계정이 하나도 없을 때만 운영자 1명), `AX_ACCOUNTS_FILE`(기본: 회사 연결 파일 옆 `accounts.json`), `AX_REVOKED_SESSIONS_FILE`(기본: 회사 연결 파일 옆 `revoked_sessions.json`)
