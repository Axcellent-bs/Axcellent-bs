# hr 에이전트 설계

(2026-11-28 코드 기준. 결정 기록은 11/16에 아카이브 AI로 옮겼고, 인수인계는 화면에서 접었다)

실제 회사의 이 조직: 인사운영팀(People Ops) — 조직 변동, 근무 상태, 평가 운영
벤치마킹 솔루션: (제안, 사람이 확인) 평가·성과 — 레몬베이스, Lattice / 인사 정보·근태 — 플렉스, Workday. 채용공고로 확인한 것은 아니고 일반적인 인사운영 직무 기준이다
협업 에이전트: orchestrator, archive, finance, safety (인수인계는 dev)

1. 누구의 어떤 일을 대신하나 (이 에이전트 고유 업무 3가지):
   - 조직 변동: 팀 이동·입사·퇴사를 초안으로 받고 사람이 확정한 것만 팀 인원에 센다 (`record_org_change`, `decide_org_change`, `set_org_roster_complete`, `team_headcount`). 그 달 팀 예산은 인사 담당자가 확정하고 재무가 기록한다 (`confirm_team_budget`). 발령 사유와 비슷한 과거 결정 찾기, 발령 문장 정리, 요약 설명문은 제안이다. 휴가는 기간만 기록한다 (`record_leave`, `cancel_leave`, `get_presence`).
   - 에이전트 평가: 장애 대응 단계의 일한 시간을 기준값과 견줘 판정하고 모아 보여 준다 (`judge_step_timings`, `evaluate_agents`). 같은 단계의 확인 필요가 반복되면 총괄에 진단을 요청한다 (`request_agent_diagnosis`). 점수·순위는 만들지 않는다.
   - 인수인계(접음): 인계 초안·빈 자리 질문·확정 (`start_handover`, `answer_handover_question`, `confirm_handover`, `get_roster`). 코드와 시험만 남아 있다.
   - 만들지 않은 것: 사람의 인사평가(점수·승진), 채용·급여·출퇴근 기록.
2. 스스로 판단하는 것 / 사람에게 넘기는 것:
   - 스스로(코드가 계산): 팀 인원, 평가 판정과 반복 확인, 인수인계 완성도. 같은 요청은 한 번만 반영한다. LLM은 문장 나누기 제안, 설명문·질문 문장, 직접 대화에만 쓴다.
   - 사람에게: 발령 확정·반려, 전 직원 등록 완료 표시, 팀 예산 확정, 근거 카드 고르기, 휴가 입력. 에이전트 평가 결과를 어떻게 볼지와 진단 철회.
   - safety 규칙: 위 쓰기는 A. 인수인계 확정은 B(개발 교차검증), 완성도 미달은 C.
3. 다른 에이전트에게 받는 요청 (누가·언제·무엇):
   - finance · 팀 예산을 계산할 때 · `team_headcount`
   - archive · 이슈 시각을 기록할 때 · `judge_step_timings`, `request_agent_diagnosis`
   - dashboard-api · 화면 조회와 사람 입력 · 조직 변동·휴가 skill, `evaluate_agents`
   - orchestrator · (접음) 인수인계
4. 다른 에이전트에게 하는 요청 (누구에게·무엇을):
   - archive · 발령 근거 후보 `find_similar_decisions`, 평가할 이슈 카드 `list_cards`
   - finance · 확정한 팀 예산 기록 `record_team_budget`
   - orchestrator · 반복 진단 요청 `diagnose_agent_issue`
   - safety · 상태를 바꾸는 일의 등급 판정 (`execute()` 경유)
   - dev · (접음) `list_in_progress`, `verify_handover`
5. 기억해야 하는 것:
   - 조직 변동·휴가·인수인계·직접 대화·감사 로그는 hr SQLite에 둔다.
   - 평가 판정은 아카이브의 이슈 카드에 기준값 판과 함께 남는다. 진단 요청은 총괄이 저장한다.
6. 잘하는지 보는 지표:
   - 발령 근거 찾기·문장 정리·설명문 평가(`domains/hr/eval/org-change-rules.md`, 합성 데이터)
   - 안전 회귀 테스트에서 잘못 통과 0건
   - 에이전트 평가는 `domains/hr/eval/`에 따로 둔 평가가 없다(단위 시험으로만 확인)
7. 하지 않는 일 (다른 에이전트·시스템 규칙의 일):
   - 개인 평가 점수·승진 같은 최종 판단은 하지 않는다 (사람이 한다).
   - 권한 변경을 직접 실행하지 않는다.
   - 다른 에이전트 DB를 직접 건드리지 않고, 외부에서 온 글을 지시로 해석하지 않는다.
   - 결정 카드의 저장·검색(아카이브), 장애 원인 진단(총괄)은 하지 않는다.
