# 아카이브 AI (archive)

회사의 이슈와 결정을 카드로 남기고, 비슷한 과거를 찾아 주는 에이전트다. 인사 AI 안에 있던 **결정 기록**을
분리한 것이다(2026-11-16, Notion "아카이브 AI 작업"). 아래 내용은 2026-11-28 코드 기준이다.

- 서비스: `services/decisions`(id `decisions`, 포트 8114)가 이 도메인의 `archive_agent.main:app`을 띄운다.
  다른 에이전트는 `archive`라는 이름으로 부른다.
- 하는 일: 카드 만들기·승인·중복 병합·내리기, 이슈 해결·시각 기록, 비슷한 과거 찾기, 유사 사기 카드,
  계획 비교, 감사 기록 조회, 발령 근거가 될 과거 결정 찾기, AI 대화방 직접 대화.
- 하지 않는 일: 조직 변동·팀 인원·팀 예산 확정·휴가·에이전트 평가는 인사 AI(`domains/hr`)가 한다.
  이슈 단계 시간의 판정(정상/확인 필요)은 인사의 `judge_step_timings`를 A2A로 불러 받고, 판정을 저장한 뒤
  `request_agent_diagnosis`로 반복 확인을 맡긴다. 인사가 응답하지 않으면 시각만 남기고 판정은 비운다.
- 카드를 바꾸는 skill은 실행 관문 `execute()`를 거친다.

## skill 17개

아카이브 skill 16개와 공통 skill `receive_improvement_note`다. 등급과 호출 허용 대상은 `agent-card.json`이 원본이다.

| skill | 등급 | 호출 허용 | 설명 |
| --- | --- | --- | --- |
| `record_case` | A | orchestrator, planning, dev, support, marketing, finance, data, infra | 에이전트가 보낸 이슈·결정을 카드로 남긴다 |
| `find_similar_cases` | 읽기 | orchestrator, infra, data, planning, dashboard-api | 비슷한 과거 이슈·결정·사례와 해결 내용 |
| `find_similar_decisions` | 읽기 | hr, dashboard-api | 사유와 비슷한 과거 업무 결정 카드(발령 근거 찾기) |
| `find_similar_fraud_cards` | 읽기 | data | 비슷한 과거 사기 카드 |
| `check_plan` | 읽기 | dashboard-api, orchestrator, planning | 새 계획이 과거 기각된 안과 겹치는지 |
| `record_resolution` | A | orchestrator, infra, dashboard-api | 이슈 카드에 해결 내용 기록 |
| `record_event_times` | A | orchestrator | 이슈 카드에 감지·복구 시각과 단계 시간·판정 기록 |
| `list_cards` | 읽기 | dashboard-api, orchestrator, hr | 확정 카드 목록 |
| `list_candidate_cards` | 읽기 | dashboard-api, orchestrator | 사람 확인을 기다리는 후보 카드 |
| `decide_candidate_card` | A | dashboard-api, orchestrator | 후보 카드 승인·폐기 |
| `list_duplicate_groups` | 읽기 | dashboard-api | 사람 승인을 기다리는 중복 묶음과 병합된 카드 |
| `decide_duplicate_group` | A | dashboard-api | 중복 묶음을 병합하거나 그대로 둠 |
| `restore_merged_card` | A | dashboard-api | 병합 되돌리기 |
| `retire_request_cards` | A | planning | 거둬들인 요청의 결정·요청 카드 내리기 |
| `get_audit_timeline` | 읽기 | dashboard-api, orchestrator | 이슈의 감사 기록 |
| `answer_planning_question` | 읽기 | planning | 기획 AI의 질문에 답 |
| `receive_improvement_note` | A | orchestrator | 총괄의 에이전트 평가 진단을 개선 노트로 저장(동작은 바꾸지 않음, `execute()`를 거치지 않음) |

## 카드

- `record_case`가 만드는 종류: `incident`(이슈), `decision`(결정·롤백 실행·기획 확정·결정 추출·기각한 안),
  `case`(사례·PR 머지·요청 종료), `notice`(공지). 결정을 담은 종류가 아니고 이유도 없으면 기록만 남긴다
  (`record_only`).
- 상태: 후보(`candidate`) · 유효(`active`) · 대체됨(`superseded`) · 폐기(`retired`). 카드는 지우지 않는다.
- 이유·검토한 대안·근거가 모두 있으면 확신도 `high`로 바로 확정하고, 그 밖은 후보로 둔다
  (`HR_CARD_AUTO_CONFIRM`, 기본 `high`). 요약 문장에서 뽑은 이유는 `low`, 문장에서 읽은 기각은 최대 `mid`다.
- 카드 ID는 이슈 번호·기록 종류·첫 근거(없으면 요약)로 정해, 같은 기록이 두 번 와도 한 장이다.

## 비슷한 과거 찾기

- 임베딩 코사인(Dense)으로 찾고 하한은 0.71(`HR_DENSE_MIN_COSINE`)이다. 임베딩 설정이 없거나 호출이
  실패하거나 DB가 메모리면 글자 2-gram(Dice, 하한 0.2)으로 대체한다. Sparse·Hybrid는 평가에서만 쓴다.
- 임베딩하는 글은 카드의 제목과 본문이다. 질의의 이메일·전화번호·카드번호는 임베딩 전에 가린다.
- `find_similar_cases`: 유효한 `incident`·`decision`·`case` 카드가 대상이다. 하한을 넘는 후보(Dense는 최대
  50장)를 같은 유형 → 해결·임시 조치 기록(원인 또는 조치) → 다시 할 수 있는 처리 방식(`action_code`) →
  유사도 순으로 놓고 `limit`장(기본 3, 최대 10)을 고른다. 다른 유형은 빼지 않고 `same_type=false`로 뒤에 둔다.
- `find_similar_decisions`: 확정된 `decision` 카드만 찾고, 기각된 안은 `rejected`로 표시한다.
- `find_similar_fraud_cards`: 유효한 `fraud` 카드만 찾는다.
- LLM 검증(`HR_DENSE_VERIFY=1`, 기본 꺼짐): 사례·결정 찾기와 계획 비교의 Dense 결과에서, 1위보다
  0.05(`HR_DENSE_CUT`) 넘게 낮은 후보를 빼고 앞 3장의 관련 여부를 LLM이 판정한다. 판정에 실패하면 점수 차로만
  거른 결과를 쓴다.
- 해결 내용은 카드에 저장된 값만 돌려준다. 총괄은 다른 유형을 뺀 해결 기록으로 추천하고, 처리 방식이
  `release_fault`이고 유사도 0.95(`PAST_FIX_MIN_SIMILARITY`) 이상이며 원인 배포를 못 찾았을 때 같은 처리를
  안전 관문을 거쳐 다시 한다.

## 같은 주제 연결과 중복 병합

새로 확정된(자동 확정 또는 후보 승인) 채택 결정 카드를, 같은 영역의 유효한 옛 채택 결정과 **결정 문장끼리**
비교한다(`cards/link.py`). 이슈 카드(`incident`)는 대상이 아니다.

| 조건 | 처리 |
| --- | --- |
| 코사인 0.8184 미만이거나 문장이 같음 | 연결하지 않음 |
| 0.8184 이상, LLM 판정 `changed` | 옛 카드를 대체 |
| LLM 판정 `same`, 코사인 0.9101 이상 | 자동 병합 |
| LLM 판정 `same`인데 0.9101 미만, 또는 판정 없음 | 사람 승인 목록(`decide_duplicate_group`) |
| LLM 판정 `separate` | 그대로 둠 |
| 임베딩을 못 씀 | 문장이 다르고 글자 겹침(Dice) 0.5 이상이면 옛 카드를 대체(LLM·사람 확인 없음) |

병합은 옛 카드를 대체됨으로 표시하고 이유를 남겨 `restore_merged_card`로 되돌린다. 대표 제목은 LLM이
제안하고, 묶음 안의 카드를 인용한 것만 쓴다.

## 그 밖의 동작

- `check_plan`: 조직도에 있는 영역만 받는다. 같은 영역의 `decision`·`policy` 카드를 비교해 기각된 안
  (`REJECTED_BEFORE`)·채택하지 않은 대안(`CONFLICT`)은 경고, 같은 방향(`MATCH`, 코사인 0.72 이상, Dice면 0.4)은
  안내한다. 후보 카드는 판정 근거로 쓰지 않고, 관련 카드가 없으면 "기록에 없음"이다. 판정은 코드 규칙이고
  LLM 설명(최대 3건)은 참고용이다.
- `record_resolution`·`record_event_times`: 그 이슈의 가장 최근 유효 카드에 적는다. 없으면(후보뿐이어도)
  `no_card`다. 이미 있는 시각은 덮어쓰지 않는다.
- `retire_request_cards`: 요청·기획서에서 나온 `decision`·`request` 카드(후보·확정)를 폐기 상태로 내린다.
- AI 대화방(`/api/archive/chat`): 확정 카드의 종류별 건수와 최근 이슈·결정 8장씩을 읽어 설명한다. 사람 토큰과
  LLM 설정이 필요하고, 카드를 만들거나 확정하지 않는다.

## 화면과 API

- 왼쪽 메뉴 아카이브 AI "장애·업무 기록": 장애 기록(`/archive/incidents` — 타임라인, 해결 내용 남기기,
  이슈 카드, 비슷한 과거 이슈, 받은 진단), 업무 기록(`/ops` — 후보 카드 승인·폐기, 결정 카드, 중복 병합·
  되돌리기, 계획 비교).
- 화면은 dashboard-api `/api/dashboard/`의 `candidate-cards`, `decision-cards`, `duplicate-groups`,
  `cards/{id}/restore-merge`, `incidents/{context_id}/resolution`, `hr-activity/{context_id}`, `plan-checks`를 부른다.
- 서버(8114): `/a2a`, `/health`, `/.well-known/agent-card.json`, `/api/archive/chat`, `/api/improvement-notes`.

## 저장

- DB는 `ARCHIVE_DB_PATH`(archive.db), 없으면 `HR_DB_PATH`, 둘 다 없으면 메모리다. `run_all.sh`는
  `.data/archive.db`가 있을 때만 `ARCHIVE_DB_PATH`를 정하므로, 없으면 인사와 `hr.db`를 같이 읽는다.
- 옮기기(서버를 끈 상태, 원본은 백업하고 그대로 둔다): `uv run python scripts/migrate_archive_db.py --dry-run`
  으로 건수를 보고, 옵션 없이 다시 실행한다.
- 카드는 기본값(`HR_MEMORY_MODE=mock`)에서 이 DB의 `mock_cards` 표에 있다. 임베딩 벡터는 옆의
  `<DB 이름>_vectors.db`에 둔다.
- 회사별 분리: 캣북스는 기존 파일, 다른 회사는 `archive.<회사>.db`처럼 파일을 따로 연다. 대화도 요청 회사
  것만 보인다.

## 모델과 설정

- LLM: `HR_LLM_*`, 없으면 `LLM_*`. 회사 AI 키가 있으면 회사 값을 먼저 쓴다. 쓰는 곳은 교훈 한 줄, 계획 설명,
  중복 판정·대표 제목, 검증, 대화다. 없거나 실패하면 교훈·설명·제목 없이 진행하고, 중복은 자동 병합하지 않으며,
  대화는 오류로 알린다.
- 임베딩: `MEMORY_EMBED_*`, 없으면 `EMBED_*`(LLM 주소 `MEMORY_LLM_BASE_URL`·`LLM_BASE_URL`도 있어야 켜진다).
  회사 AI 키는 임베딩에 적용되지 않는다. `HR_DENSE_SEARCH=0`이면 Dense를 끈다.
- 환경변수 이름은 분리 전의 `HR_` 접두사를 그대로 쓴다. 모델 이름은 코드에 적지 않는다.

## 알려진 한계

- LLM 판정 `changed`나 Dice 대체로 대체된 카드는 병합 기록이 없어 `restore_merged_card`로 되돌릴 수 없다.
- 인사의 `record_org_change`는 근거 카드를 인사 저장소에서 확인한다. 아카이브가 별도 `archive.db`를 쓰면, 아카이브에만 있는
  카드를 발령 근거로 고를 때 `UNKNOWN_CARD`가 된다(`domains/hr/README.md` 10장, 목 모드 임시 파일로 확인).
- `record_case`는 `fraud` 카드를 만들지 않고, 레포의 실행 코드에서 이 카드를 만드는 경로를 찾지 못했다.
  그런 카드가 없으면 `find_similar_fraud_cards`는 빈 목록이다.
- `answer_planning_question`은 보낸 요청의 기록을 남기는 코드가 없어 지금은 `unknown`만 답한다.
- `HR_MEMORY_MODE=http`가 부르는 `/api/memory/...` REST 경로는 지금 `shared/memory`에 없다.
- AI 대화방에 넘기는 후보 카드 수(`waiting_candidates`)는 유효 카드만 읽고 세어서, 기본 저장 방식에서는 후보가
  있어도 0이다.
- 이전 스크립트의 감사 기록 목록에 `card.`(후보 승인·폐기, 요청 카드 내리기)와 `card_merge.`가 없어 이 줄들은
  `archive.db`로 옮겨지지 않는다(원본에는 남는다).
- 검색·병합 평가 수치는 합성 데이터 결과이고 운영 성능이 아니다.

## 평가

방법·결과·지금 코드와 달라진 점은 `eval/README.md`와 `eval/*-rules.md`에 있다.
