# 고객 의뢰 카탈로그 조사 (총괄 의뢰 자동 넘김, 0단계)

고객사 담당자가 AI 대화방에서 "~ 만들어주세요 / ~ 해주세요"라고 의뢰하면 총괄이 알맞은 부서로 넘긴다.
이 문서는 총괄이 **부르는 일(skill) 목록**을 조사한 것이다. 코드를 읽어 정리했고 코드는 바꾸지 않았다.
조사일 2026-11-19, 기준 `dev`. 분류기(1단계)가 고를 "일 목록"의 재료이며, 확인하지 못한 것은 맨 아래에 모았다.

> 날짜가 붙은 조사·갱신 기록이다. 지금 총괄 동작과 다른 점은 맨 아래 "현재 상태(2026-11-28 기준)"에 있다.

## 기준

- 등급은 부서 카드(`services/*/agent-card.json`)의 `grade`다. 실제 등급은 안전 관문
  `shared/safety/src/ax_safety/rules/registry.toml`의 `base_grade`가 우선한다.
  카드가 A여도 registry에서 B·C인 것: `publish_sns`(C), `start_campaign`(B), `generate_media`(B),
  `rollback_deployment`(B), `confirm_handover`(B).
- 총괄이 부를 수 있는 일은 카드 `allowed_requesters`에 `orchestrator`가 있는 것이다.
  `*_chat_*`는 사람 대화용, `receive_*`·`record_*`는 부서 간 기록용이라 **의뢰로 받지 않는다**.
- 읽기(read) 일은 승인 없이 바로 시켜도 된다. 상태를 바꾸는 일(A·B·C)은 안전 관문과 승인을 거친다.
  재시작 뒤 이어가기도 이 구분을 쓴다(`work_requests.py`: 읽기는 다시 시키고, 그 밖에는 사람 확인).

## 부서와 서비스

| 부서 | 서비스 id |
| --- | --- |
| 총괄 | orchestrator |
| 고객지원 | inquiry, claims, settlement, reviews |
| 마케팅 | coupon |
| 재무 | finance |
| 데이터분석 | data |
| 인사 | handover(화면에서 접힘), org |
| 아카이브 | decisions |
| 기획 | planning |
| 개발 | dev |
| 인프라 | incident (hosts는 일·카드 없음) |

## 의뢰로 바로 쓸 만한 읽기 일 (총괄 호출 가능, 상태 변경 없음)

| 부서 | 일 | 의뢰 예시 |
| --- | --- | --- |
| 데이터분석 | `sales_analysis` | "이번 달 매출 분석해 주세요" |
| | `kpi_summary`, `activity_report` | "AI 처리 성과 요약해 주세요" |
| | `anomaly_detection`, `impact_analysis`, `root_cause_hypotheses` | "어제 결제 실패가 튄 곳이 있나요" |
| | `segment_*`, `basket_pairs`, `retention`, `channel_value` | "30대 남성이 즐겨 사는 책" |
| | `event_proposal` | "12월 이벤트 제안해 주세요" |
| | 트렌드 계열(`trend_scan`, `keyword_trend`, `video_explorer` 등) | "요즘 뜨는 키워드" |
| | `campaign_effect`, `campaign_result`, `video_performance` | "지난 캠페인 효과 있었나요" |
| | `trend_report_create` (오래 걸림, 자체 큐) | "경쟁사 대비 트렌드 보고서 만들어 주세요" |
| 고객지원 | `list_inquiries`, `inquiry_overview`, `feedback_overview` | "답변 대기 문의 보여 주세요" |
| | `list_claims`, `claim_stats`, `book_issue_stats` | "이번 달 환불 클레임 몇 건?" |
| | `seller_settlement*` | "지난주 판매자 정산서" |
| | `list_at_risk_customers` | "이탈할 고객 목록" |
| 재무 | `closing_report`, `finance_insights`, `review_campaign_budget` | "이번 달 손익 정리해 주세요" |
| 마케팅 | `list_active_notices`, `list_campaign_briefs`, `draft_notice`, `draft_sns_post`, `build_campaign_link` | "점검 공지 초안 써 주세요" |
| 인프라·개발 | `diagnose_incident`, `verify_recovery`, `find_related_prs`, `list_dev_outcomes`, `list_in_progress` | "이번 주 개발 결과" |
| 아카이브·인사 | `find_similar_cases`, `list_cards`, `team_headcount` | "다음 달 팀별 인원" |

데이터분석 카드는 54개 일이 있고 거의 전부 읽기이며 `handoff`가 꺼져 있다(서비스가 꺼져 있으면 사람
할 일함으로 넘기지 않고 `service_disabled`로 거절한다).

## 상태를 바꾸므로 승인이 필요한 일 (총괄 호출 가능)

| 부서 | 일 (등급) | 의뢰 예시 |
| --- | --- | --- |
| 기획 | `create_ticket`(A), `withdraw_ticket`(A) | "회원 등급 기능 만들어 주세요" (개발·기능 요청의 기본 창구) |
| 마케팅 | `publish_notice`(A), `start_campaign`(B), `generate_media`(B), `publish_sns`(C, 항상 사람 승인) | "인스타에 올려 주세요" |
| 고객지원 | `create_claim`, `request_compensation`, `send_reply`, `set_inquiry_status`, `request_change`(A), `request_seller_settlement`(A, 지급 확정은 C로 보류될 수 있음) | "주문 환불 접수해 주세요" |
| 인프라 | `rollback_deployment`(B) | "이 배포 되돌려 주세요" |
| 데이터분석 | `event_proposal_send`(A) | "이 제안 기획에 넘겨 주세요" |

## 의뢰로 받지 않는 일

- 부서 간 기록·응답용: `receive_*`, `record_*`, `answer_planning_question`, `receive_improvement_note`
- 사람 화면 전용: 고객지원 `decide_claim`·`purge_*`·`reveal_original`, 인사 `decide_org_change` 등
- 사람 대화용: `orchestrator_chat_*`, `*_chat_*`
- 장애 대응 자동 판단용: `release_fault`, `link_incident`, 마케팅 장애 SNS 계열
- 인사 handover는 화면에서 접힌 서비스라 의뢰 대상에서 뺀다

## 의뢰 흐름에 쓸 연결 (데이터분석 → 기획 → 마케팅)

- 데이터분석 `trend_report_create`는 총괄 호출 가능(읽기). 입력은 `request_text` 또는 product·target·competitors·keywords.
  오래 걸려 자체 큐로 돌고 끝나면 `data.trend_report_ready` 이벤트를 낸다.
- 기획 `receive_insight`는 총괄 호출 가능(A). 영상 제작안(`VideoPlan`) 연결은 기획 쪽 작업이다.
- 마케팅 영상·이미지 제작은 `generate_media`(B)다. 영상 제작은 데이터분석에는 없다.

## 확인하지 못한 것

- 안전 관문(safety) 서버의 일 목록(에이전트 카드가 없다)
- `market_coverage`, `finance_insights`의 입력 모양(카드에 적힌 입력 이름이 실제와 맞지 않는다)
- 실제 부서가 A2A 긴 작업(`WORKING`·`task.progress`·`task.completed`)을 쓰는 곳: 계약과 시험용 가짜 부서에만 있고 실제 도메인에서는 찾지 못했다(전수 검색은 못 함). 데이터분석 쪽 PR이 오기 전까지는 `trend_report_create`를 이 방식으로 받을 수 없다.
- `purge_customer_data`(registry C)와 카드 등급이 일치하는지
- `services.py`는 서비스 15개를 정의하는데 주석·CLAUDE.md는 13개라고 적혀 맞지 않는다

## 일마다 부서에 보낼 입력 칸 (17번 조사, 2026-11-20)

총괄이 단독 의뢰를 부서에 시킬 때 지금은 입력을 비워(`{}`) 보낸다(`request_runner.py` `_input_of`:
앞 단계 번호가 없으면 `{}`). 아래는 일 목록 18개(`request_tasks.py`)가 부르는 skill이 실제로 받는 입력이다.
코드를 읽어 정리했고 코드는 바꾸지 않았다. 기준 `dev` c96e614d. 확인하지 못한 것은 "미확인"으로 적었다.

### 공통 사실

- 계약 모델은 `extra="forbid"`다(`shared/contracts/.../schemas/common.py`). 그래서 `input`에 모르는 칸
  (예: `request_text`)을 끼워 보내면 `invalid_input`으로 거부된다. `trend_report_create`만 `request_text` 칸이 있다.
- 부서 handler는 `request.input`만 검증한다. 고객 문장을 `untrusted`에서 읽는 skill은 조사한 20개 중 없다.
  `untrusted`는 LLM 프롬프트의 데이터 블록에 넣을 때만 쓰인다(`shared/agent-template/.../llm.py`).
  따라서 **고객 문장을 쓰려면 `input`의 알맞은 칸에 넣어야 한다**(`untrusted`에만 두면 부서가 못 본다).
- 빈 입력 `{}`의 거부 모양은 부서마다 다르다. data·support·finance·marketing·dev·planning은
  `FAILED` + `invalid_input`, hr·archive는 `REJECTED` + `INVALID_INPUT`이다.
- data의 `sales_analysis`·`segment_question`·`event_proposal`은 `input.tenant_id`(기본 `shop-demo`)가 호출
  `meta.tenant_id`와 다르면 `invalid_input`이다. `tenant_id`는 보내지 말고 기본값을 쓴다.

### 입력 없이(`{}`) 돌아가는 일

| 일 | skill | 비고 |
| --- | --- | --- |
| 매출 분석 | `sales_analysis` | 기본 최근 7일. `period`는 today·7d·30d만 |
| 문의 현황 정리 | `inquiry_overview` | handler가 입력을 검증하지 않음. 기간 필터 없음 |
| 클레임 현황 정리 | `claim_stats` | 입력을 읽지 않음. 기간 필터 없음 |
| 판매자 정산 조회 | `seller_settlement` | `period`(ISO 주) 없으면 기본 주. 판매 서버 자료가 없으면 `shop_unavailable` |
| 손익 정리 | `closing_report` | 기본 오늘 일 손익. `period`는 day·week·month |
| 트렌드 보고서 | `trend_report_create` | `{}`면 `caller="human"`이라 동기로 끝난다(아래 참고) |

### 입력이 필요한 일

| 일 | skill | 필수 입력 | 고객 문장에서 채우기 |
| --- | --- | --- | --- |
| 고객층 분석 | `segment_question` | `text`(1~200자) | 문장을 그대로 `text`에 넣는다 |
| 비슷한 과거 기록 | `find_similar_cases` | `query` | 문장을 그대로 `query`에 넣는다 |
| 트렌드 보고서 | `trend_report_create` | 없음(전부 선택) | 문장을 `request_text`(4000자)에 넣는다. 제품·타깃·형식은 부서가 LLM 1회로 추정 |
| 이벤트 제안 | `event_proposal` | `month`(YYYY-MM) | 규칙: "12월"·"다음 달"을 변환 |
| 팀별 인원 | `team_headcount` | `month`(YYYY-MM) | 규칙: "이번 달"·"다음 달"을 변환. 기록 시작 전 달이면 실패 |
| 지표 이상 점검 | `anomaly_detection` | `window_from`·`window_to`(시간대 있는 시각) | 규칙: 어제·오늘·지난 N시간을 변환. 기간이 없으면 기본 24시간 같은 정책 필요 |
| 캠페인·영상 성과 | `campaign_result` | `campaign_id` | 문장에서 못 뽑는다. 고객에게 묻거나 목록에서 고른다 |
| 개발 진행 현황 | `list_in_progress` | `owner_id`(명부의 member_id) | 못 뽑는다. 로그인 사용자나 담당자 선택 필요 |
| 공지 초안 | `draft_notice` | `kind`, `facts`(장애 시각·product_id 등) | 종류는 키워드로 가능. 시각·번호는 못 뽑는다. 결과는 고정 문안 |
| SNS 글 초안 | `draft_sns_post` | `notice_id`·`coupon`·`proposal_id` 중 정확히 하나 | 못 뽑는다. 자유 문장 주제를 받는 칸이 없다 |
| 환불·교환 접수 | `create_claim` (A) | `buyer_id`, `customer_name`, `order_id`, `type`, `reason` | type·reason은 키워드로 대충 가능. 주문·구매자는 고객에게 묻거나 로그인 정보에서 |
| 기능 개발 요청 | `create_ticket` (A) | `title`, `evidence` + `idempotency_key` | 문장을 `title`로, `evidence`는 고정 문구로 가능. 외부 문구가 `input`에 들어가는 경계는 설계 판단 필요 |

### 앞 단계 결과에서 받는 일 (홍보 영상 흐름)

| skill | 입력 | 받는 곳 |
| --- | --- | --- |
| `trend_report_insight` (읽기) | `report_id` | 앞 단계(`trend_report_create`)의 결과 번호 |
| `receive_insight` (A) | `insight_id`·`title`·`summary`·`skill`·`facts`(1~12개) 등 + `idempotency_key` | `trend_report_insight`의 `output`을 그대로 |
| `generate_media` (B) | `post_draft_id`, `media_kind`, `scene_template_id` | 앞서 만든 SNS 초안과 템플릿. 문장에서 못 뽑는다 |

### 알아둘 점

- **채우는 방법별로 나누면:** 문장을 그대로 넣는 일 3개(`segment_question`, `find_similar_cases`,
  `trend_report_create`), 기간을 규칙으로 바꾸는 일 6개(`sales_analysis`, `closing_report`, `event_proposal`,
  `team_headcount`, `seller_settlement`, `anomaly_detection`), 고객에게 되묻거나 고르게 해야 하는 일
  6개(`campaign_result`, `create_claim`, `list_in_progress`, `draft_notice`, `draft_sns_post`, `generate_media`),
  앞 단계 결과를 받는 일 2개(`trend_report_insight`, `receive_insight`)다.
- **홍보 영상 마지막 단계(`generate_media`)는 입력이 앞 흐름에 없다.** 15-3번에서 3단계까지 연결한 뒤에도
  `post_draft_id`와 `scene_template_id`는 비어 있어 이 단계는 입력 채우기(19번)나 기획 쪽 결과가 필요하다.
- **`create_ticket`의 요청자 불일치:** 부서 카드 `allowed_requesters`에는 `orchestrator`가 있지만 안전 규칙
  `registry.toml`의 `create_ticket`은 `requesters = ["planning", "dev"]`다. 총괄이 부를 때 안전 관문이
  거절하는지는 미확인이다(시험으로 확인해야 한다).
- **`create_claim` 설명 칸:** 입력 모델 독스트링은 "사유 설명은 `untrusted.description`"이라 하나 handler에서
  읽는 코드를 못 찾았다(미확인).
- **`trend_report_create`의 `caller`:** 긴 작업(`WORKING` → `task.progress` → `task.completed`)으로 받으려면
  입력에 `caller="orchestrator"`를 넣어야 한다(기본 `"human"`은 동기 응답). 총괄은 이 값을 아직 보내지 않는다.
  완료 결과는 `output.report_id`이며 `request_tasks.py`의 `ref_key="report_id"`와 맞는다. 접수 응답은
  `task_id`(`tsk_…`)와 `expected_seconds`(최소 120)이고 진행 알림은 120초마다 온다.
- **지금 입력이 비어도 돌아가는 단독 의뢰는 5개**(`sales_analysis`, `inquiry_overview`, `claim_stats`,
  `seller_settlement`, `closing_report`)다. 나머지 단독 의뢰는 입력 부족으로 부서가 거절한다. 18번(공통 입력
  채우기)과 19번(부서별 칸 연결)이 이 틈을 메운다.

## 2026-11-26 갱신: 의뢰 영상 유튜브·인스타 올리기

위 "상태를 바꾸므로 승인이 필요한 일" 표의 마케팅 행이 낡았다(11/20 조사 당시 "인스타에 올려
주세요" 예시로 적힌 `publish_sns`는 실제로는 SNS 글(텍스트) 게시지, 의뢰로 만든 영상을 유튜브·
인스타에 올리는 일과는 다르다 — 그 일은 당시 총괄이 부를 수 있는 의뢰 목록에 아예 없었다).

`video_publish_youtube`·`video_publish_instagram` 두 일을 추가해 이 틈을 메웠다:

- 최근 의뢰 영상 찾기(`list_request_videos`, 읽기) → 제목·설명 또는 캡션·해시태그 초안
  (`request_video_youtube_draft`/`request_video_instagram_draft`, 읽기, 초안 없으면 AI가 만든다) →
  올리기 요청(`request_video_youtube_request`/`request_video_instagram_request`, 등급 C, 항상 사람 승인)
- 의뢰 번호는 고객이 모르므로 `campaign_performance`와 같은 방식으로 마케팅 의뢰 영상 목록에서
  가장 최근 것을 찾아 쓴다("latest" 단계, `limit=1`)
- 다섯 skill 모두 카드(`allowed_requesters`)에 `dashboard-api`만 있어 총괄이 못 불렀다.
  `domains/marketing/agent-card.json`·`services/coupon/agent-card.json` 둘 다에 `orchestrator`를 추가했다
  (총괄이 실제로 부르는 카드는 `services/coupon/agent-card.json`이고, `domains/marketing/`쪽은 참고용이라
  테스트가 둘을 맞춰 본다 — `test_brief_creative.py`·`test_youtube_stats.py` 패턴)

## 2026-11-26 후속: 중복 올리기 방지, 영상 지정은 아직 안 됨

이태윤 님이 #1916 리뷰에서 짚은 것 중 하나는 처리했고, 하나는 지금 구조로는 못 한다(이유를 적는다).

- **처리함 — 이미 올린 영상이 "최근"으로 또 뽑히는 문제**: `list_request_videos`에 입력
  `exclude_platform`("youtube"·"instagram")을 추가했다. `video_publish_youtube`·
  `video_publish_instagram`의 "latest" 단계가 이 칸으로 그 플랫폼에 이미 올렸거나(`done`) 승인
  대기 중인(`awaiting_approval`·`uploading`·`posting`) 영상은 빼고 그다음 최근 영상을 고른다.
  `list_request_videos_skill`(handlers.py)만 읽어서 거르고, 모자라면 내부적으로 더 넓게
  가져온 뒤(최대 `limit*5`, 최소 20) 거른다.
- **못 함 — 대화방의 특정 의뢰 카드 안에서 "이 영상 올려줘"로 영상을 지정하는 것**:
  `list_request_videos`는 이미 `request_id`로 한 의뢰의 영상만 보는 기능이 있다(`RequestPublish.tsx`
  버튼이 이렇게 쓴다). 문제는 **총괄 대화방에 새로 들어오는 글이 그 request_id를 모른다**는 것이다 —
  의뢰 접수(`request_intake.receive`)는 글 하나마다 새 의뢰 번호를 만들고, 의뢰 기록에 "이 글이
  어느 전에 만든 영상 이야기인지" 적을 칸도, 그 값을 채울 화면도 없다(회사 캐릭터 고르기처럼
  사람이 화면에서 고르는 값을 미리 받는 구조 자체가 없다는 뜻). 고객 문장에서 `wr_...` 같은 번호를
  정규식으로 뽑아 채우는 건 `request_inputs.py`의 설계 원칙(문장에서는 기간·숫자만 읽는다, 지시로
  해석하지 않는다)에 어긋나 하지 않았다. 제대로 하려면 화면이 "이 의뢰 카드에서 보낸 글"이라는
  표시(새 입력 칸 + API)를 총괄에 같이 보내야 하는데, 이건 화면 쪽 일이 같이 필요해 범위를 넘는다.
  지금은 `exclude_platform`로 중복만 막고, 다른 영상이 섞이는 위험은 등급 C의 총괄 사전 승인(사람이
  올리기 전에 어떤 영상인지 보고 거를 수 있다)에 맡긴다.

### 2026-11-26 재후속: 이태윤 님 PR #1920 리뷰 반영

- **"최근" 영상이 0건일 때 안내문**: `latest` 단계가 결과 번호를 못 구하면(모두 걸러짐) `draft` 단계가
  일반 실패(NO_REF, 사람 확인)로 떨어지던 걸, `TaskStep.empty_ref_note`를 추가해 안내문과 함께
  건너뜀으로 닫고 의뢰를 "다 마쳤다"(`done`)로 끝내게 했다(`request_tasks.py`·`request_runner.py`).
  대화방엔 "아직 유튜브(인스타)에 새로 올릴 의뢰 영상이 없어요..."로 보인다. 다른 `takes_ref` 쓰는
  일은 `empty_ref_note`가 기본 `None`이라 그대로 일반 실패다.
- **backfill 범위 축소**: `list_request_videos_skill`(handlers.py)의 썸네일 ffmpeg 보충을, 넓게 가져온
  전체(최대 20건)가 아니라 `exclude_platform` 거르고 남긴 건(실제로 돌려줄 건)에만 돌리게 순서를
  바꿨다.
- **승인 카드 확인(요청받음)**: 의뢰 번호(`report.summary` 텍스트)·만든 시각(`Review.created_at`)은
  카드에 보이지만, 썸네일은 **의도만 있고 실제로는 저장이 안 된다** —
  `request_video_youtube.py`가 `cover_media_id`/`cover_token`을 params에 실어도
  `ax_safety.gate._hold()`가 Review 저장 시 `summary`만 뽑고 나머진 버린다. 이슈
  [#1927](https://github.com/Axcellent-bs/Axcellent-bs/issues/1927)로 만들어 뒀다.
- **못 함(1번, 위 문단)**은 이슈 [#1926](https://github.com/Axcellent-bs/Axcellent-bs/issues/1926)으로
  만들었다 — `origin_request_id`를 성과 측정·재제작에도 쓸 공통 칸으로 설계.

## 대화방 인프라 의뢰 (2026-11-26)

- 읽기만 연다: `current_incidents`(지금 장애, DejaFix 현재 장애), `latest_deployments`(배포 상태), `diagnose_incident`(원인 진단, 원인 후보만). 모두 `infra` 부서 read 단계이고 승인 없이 돈다.
- 롤백(`rollback_deployment`, B)·장애 해제(`release_fault`)·배포 실행은 대화방 의뢰로 열지 않았다. 의뢰 문장에서 서비스·버전을 안전하게 정할 길이 없고, 승인 뒤 바로 운영 롤백이 실행되는 길이 생긴다. 필요하면 별도 설계(사건 맥락 + 전용 승인 카드)가 먼저다.

## 현재 상태(2026-11-28 기준)

위 조사 기록 가운데 지금 총괄 동작과 다른 것만 적는다. 일 목록의 기준은 `request_tasks.py`다.

- **일 목록:** 24개다(홍보 영상 흐름 1 + 그 밖 23). 11/20 조사 때의 18개에 영상 올리기 2개, 인프라 읽기 3개, 롤백 상태 읽기 1개가 더해졌다.
- **승인:** "상태를 바꾸는 일(A·B·C)은 안전 관문과 승인을 거친다" 중 총괄이 먼저 사람 승인을 받는 것은 고객 문장에서 입력이 나오는 상태 변경(기능 개발 요청·환불·교환 접수)과 C 등급 단계(유튜브·인스타 올리기)뿐이다. 그 밖의 A·B는 에이전트의 안전 관문이 정한다(#1480).
- **입력(17번 조사 뒤):** 이제 비워 보내지 않는다. 기간 말·키워드·주문 번호는 규칙(`request_inputs.py`)으로 채우고 못 채우면 되묻는다. 개발 진행 현황은 `list_dev_progress`, SNS 글 초안은 `topic`, 캠페인 성과는 가장 최근 캠페인, 환불·교환의 구매자는 로그인 계정에서 온다. 홍보 영상의 `generate_media` 입력은 마케팅 영상 초안 준비 단계가 만든다. 트렌드 보고서에는 `caller="orchestrator"`를 보낸다(#1474, #1475, #1484, #1512, #1516).
- **고객 문장:** 총괄은 의뢰 단계의 모든 에이전트 호출에 `untrusted.request_text`로도 문장을 싣는다.
- **긴 작업:** 데이터분석 트렌드 보고서(#1466)와 마케팅 영상 제작(#1532)이 총괄 호출을 긴 작업으로 받는다.
- **`create_ticket` 요청자:** `engine.py`의 주석(#1786)에는 장애 이슈의 원인 확인 요청이 기획 요청 목록에 들어간 11/25 사례가 적혀 있다. 안전 기준표의 `requesters` 표기가 총괄 호출에 어떻게 적용되는지는 이번에도 따로 확인하지 않았다.
- **팀별 인원 조회:** 11/28에는 총괄이 카드를 모으는 목록(`main.DEPTS`)에 `hr`이 없어 `org` 서비스가 켜져 있어도 `no_agent`로 실패했다. 11/29에 목록에 `hr`을 더해 고쳤다(시험으로 확인). 의뢰에는 상태만 남고 인원수는 보이지 않는다.
- **데이터분석 카드:** `services/data/agent-card.json`의 일은 11/28 기준 58개다.
