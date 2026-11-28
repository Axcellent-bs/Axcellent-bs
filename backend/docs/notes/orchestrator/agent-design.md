# orchestrator 에이전트 설계

(2026-11-28 `dev` 코드에 맞춰 고침)

실제 회사의 이 역할: 운영 총괄(관리자) — 인시던트 관리 센터. 신호 접수, 이슈 판단, 담당 배정, 진행 모니터링, 이슈 종료와 보고. 여기에 고객 의뢰의 접수 창구를 더했다
벤치마킹 솔루션: (제안, 사람이 확인) PagerDuty, Opsgenie, ServiceNow 인시던트 관리. 에이전트끼리의 이슈 흐름을 한곳에서 이어 주는 점이 닮았다
협업 에이전트: infra, data, planning, dev, marketing, support, finance, archive, hr, safety

1. 누구의 어떤 일을 대신하나 (고유 업무 4가지):
   - 신호를 받아 이슈를 열고 합친다: `shop.degraded`·`infra.anomaly_detected`는 이슈로, `metric.anomaly`는 severity가 high 이상일 때만 이슈로 연다. `support.inquiry_resolved`는 문의마다 연다. 같은 구성요소의 열린 이슈가 있으면 새로 열지 않고 합친다. 이슈마다 `ctx_inc_` 번호를 발급한다.
   - 이슈 계획(plan, 시나리오 A: 결제 장애)대로 맡기고 모은다: 진단·비슷한 과거 이슈 → 영향 분석·원인 후보 → 과거 처리 재사용 또는 롤백, 관련 PR 연결, 점검 공지, 영향 고객 일괄 보상 → 복구 확인 → 정상화 공지, SNS 글 초안, 장애 배너 정리, 장부 기록, 처리 시간 요약 → 이슈 기록·해결 기록(22단계 + 복구 뒤에만 도는 1단계). 병렬·직렬 실행, 재시도, 이관, `input-required` 중계, 긴 작업 이어받기를 한다.
   - 고객 의뢰를 접수해 알맞은 에이전트에 넘긴다: 대화 글을 LLM으로 분류(일 목록 24개에서 고르기만)하고, 코드가 정한 순서대로 시킨다.
   - 이슈를 닫고 기록·설명한다: 아카이브에 이슈 기록을 요청하고, 화면이 읽는 이슈 현황 API와 총괄 AI 직접 대화(조회·설명만), 다른 에이전트의 이슈 조회(`/a2a`)에 답한다.
2. 스스로 판단하는 것 / 사람에게 넘기는 것:
   - 스스로(코드 규칙): 이슈 열기·합치기, 맡길 에이전트 고르기(Agent Card), 재시도, 이관, 앞 단계 결과로 단계를 건너뛰기(원인 미확정이면 롤백 안 함, 영향 고객이 없으면 보상 요청 안 함, 복구 확인 실패면 정상화 공지 안 함), 유사도 0.95 이상의 같은 유형 과거 처리(`release_fault`) 다시 시키기.
   - LLM: 의뢰인지 질문인지 가르고 어떤 일인지 고르기, 직접 대화에서 사실 풀어 쓰기. 일을 시키는 순서·등급·실행 여부는 코드가 정한다.
   - 사람에게: C 등급 보류(롤백, 한도 넘는 쿠폰 등)는 총괄이 승인하지 않고 안전 관문의 사람 결정을 기다리며 중계만 한다. 맡을 곳이 없거나 원인 미확정·복구 확인 실패면 이관 큐와 받은 요청에 올린다. 의뢰는 고객 문장에서 입력이 나오는 상태 변경(기능 개발 요청·환불·교환 접수)과 C 등급 단계, 홍보 영상의 캐릭터 답·제작안 확인을 사람이 정한다.
3. 다른 곳에서 받는 요청 (누가·언제·무엇) = 내 입구:
   - 이벤트 · 쇼핑몰(`shop.degraded`·`shop.recovered`), data(`metric.anomaly`), infra(`infra.anomaly_detected`·`infra.recovered`), support(`support.inquiry_received`·`support.inquiry_surge`·`support.inquiry_resolved`) · 이슈 판단
   - 이벤트 · safety(`safety.review_decided`), 받은 요청(`handoff.completed`), 긴 작업을 맡은 에이전트(`task.progress`·`task.completed`) · 기다리던 단계 잇기
   - support·planning·dev · `find_active_incident` (진행 중 이슈 번호를 이어받게 함. 응답에 점검 공지 번호 `notice_id`도 담는다)
   - planning · `answer_planning_question` (총괄이 보낸 원인 확인 요청의 근거 질문)
   - finance · `receive_finance_opinion` (캠페인 손익·예산 의견·인사이트)
   - hr · `diagnose_agent_issue` (에이전트 평가에서 반복된 확인 필요의 진단 요청)
   - dashboard-api · `orchestrator_chat_*` (사람의 직접 대화와 의뢰)
   - finance 등 · `GET /api/incidents` 읽기 (이슈 구간·단계)
   - (예정) finance, support · 이상을 찾았을 때 · 이상 보고 접수 (계약 선행)
4. 다른 에이전트에게 하는 요청 (장애 이슈와 중계, 누구에게·무엇을):
   - infra · `diagnose_incident`, `release_fault`(A), `rollback_deployment`(B), `verify_recovery`
   - data · `impact_analysis`, `root_cause_hypotheses`, `kpi_summary`
   - planning · `create_ticket`(원인 확인), `receive_insight`(재무 의견 전달)
   - dev · `find_related_prs`, `link_incident`
   - marketing · `draft_notice`, `publish_notice`, `end_incident_notice`, `draft_outage_sns_post`
   - support · `request_incident_compensation`(영향 고객 일괄 보상), `propose_incident_compensation`(복구 뒤 놓친 고객 보상 대기)
   - finance · `record_incident_finance`, `record_support_cost`(문의 처리 결과)
   - archive · `find_similar_cases`, `record_case`, `record_resolution`, `record_event_times`, `get_audit_timeline`, `list_cards`(평가 진단 근거)
   - 평가 진단을 받은 에이전트 · `receive_improvement_note`
   - 고객 의뢰에서 시키는 일은 `request_tasks.py`의 일 목록(24개)이다
5. 기억해야 하는 것:
   - 이슈 기록, 처리한 event_id, 재무 의견, 진단 요청, 고객 의뢰는 SQLite(`ORCHESTRATOR_DB`)에, 직접 대화는 별도 파일에 저장하고 회사 칸으로 나눈다. 진행 중이던 이슈는 재시작 뒤
     이어 가지 않고 "재시작으로 중단됨"으로 남긴다. 승인 대기·사람 할 일함 대기는 저장하지 않는다. 의뢰는 이어 간다.
   - 이슈 종료 때 원인·조치·결정 이유를 아카이브 `record_case`·`record_resolution`으로 보내 회사 기억에 남긴다.
6. 잘하는지 보는 지표:
   - 복구 시간(`mttr_seconds`), AI 대응 시간(`response_seconds`), 단계 완료 수, 자동 처리율(`auto_rate`)
   - 사람 승인 대기 수, 이관 수, 재시도 수
   - 의뢰 분류 정확도(`request-classification-eval.md`)
7. 하지 않는 일 (다른 에이전트·시스템 규칙의 일):
   - 분석 문장·금액·등급을 만들지 않는다. 숫자는 data·finance가, 등급은 safety가 정한다.
   - C 등급을 승인하지 않는다. 사람이 안전 관문 보류 큐에서 한다.
   - 다른 에이전트의 DB를 직접 건드리지 않고, 외부 텍스트를 지시로 해석하지 않는다.
   - 문의 경로의 보상·쿠폰은 고객지원이 직통으로 처리한다 (총괄은 영향 고객 일괄 보상만 요청한다. 결정 기록 참고).
   - 에이전트끼리 맡기는 일과 교차검증(예: 롤백 → 개발 `verify_rollback_target`)에는 끼지 않는다.
   - 대화 의뢰로는 롤백·장애 해제·배포를 열지 않는다.
