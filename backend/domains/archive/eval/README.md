# 아카이브 AI 검색 평가 (합성 골든 셋)

카드 검색 방식(Dice, Sparse, Dense, Hybrid)을 같은 문제집으로 비교한다. **평가 데이터는 모두 합성**이다
(실제 카드 1장 + 합성 카드). 운영 데이터가 아니고 화면에서 쓰지 않는다.

> **현재 상태(2026-11-28 기준)**
> - 이 폴더의 평가는 인사 AI 안에 있을 때 시작했고, 2026-11-16 분리(#1118)로 `domains/hr/eval`에서 옮겼다.
>   옛 기록의 hr·인사 표기는 당시 이름이다. `HR_` 환경변수 이름은 지금도 그대로 쓴다.
> - 지금 코드의 값: 관련 카드 코사인 하한 0.71, 계획 비교 MATCH 0.72, 같은 주제 0.8184, 자동 병합 0.9101.
>   Dense는 기본 켜짐, LLM 검증(`HR_DENSE_VERIFY`)은 기본 꺼짐이다. 동작 설명은 `../README.md`.
> - 아래 결과는 각 절을 실행한 때의 기록이다. 달라진 점은 절마다 "현재 상태"로 적었다.

## 최종 선택
Dense(임베딩), 카드 620장(골든 120 + 방해 500) 기준. 근거와 한계는 `compare-rules.md`와 아티팩트 참고.
사전에 정한 규칙의 결과(Sparse)와 최종 선택(Dense)이 다르고, 최종 선택은 사후 판단이다.

> 현재 상태: 운영 코드는 Dense를 쓰고, 임베딩을 쓸 수 없을 때의 대체는 Sparse가 아니라 Dice다. Sparse·Hybrid
> 코드는 평가 스크립트만 쓴다.

## 파일
| 파일 | 내용 |
|---|---|
| `design.md` | 골든 셋 설계 (기능 3곳 × 군집, 질의 유형, 분할) |
| `compare-rules.md` | 비교와 선택 규칙(결과 전에 정함), 결과, 최종 선택 |
| `cards.json` | 골든 카드 120장 (실제 1장 + 합성 119장) |
| `cards_distractors.json` | 방해 카드 500장 (합성). 평가의 기본 |
| `cards_distractors_880.json` | 규모 비교 실험용 880장 (500장 포함). 1000장 평가에만 쓴다 |
| `queries.json` | 질의 100개와 정답 카드 id, 개발용/평가용 분할 |
| `run_eval.py` | 방식 하나를 평가한다: `python run_eval.py <dice\|sparse\|dense\|hybrid> [카드 수]` |
| `compare.py` | 방식 간 비교와 선택 규칙 적용: `python compare.py [카드 수]` |
| `split_eval.py` | 개발:평가 비율(5:5, 4:6)과 규모별 "올바른 개수" |
| `make_distractors.py` | 방해 카드 생성기 (시드 고정, 기본 500장) |
| `audit_distractors.py` | 정답보다 위에 올라온 방해 카드 점검 |
| `refine-rules.md` | 8-2 Dense 보완: 시험 방법과 채택 기준(결과 전에 정함), 결과, 판정 |
| `refine_eval.py` | 8-2 변형 V0~V3 평가: `python refine_eval.py <dev\|test\|holdout>` (V3는 Claude 호출) |
| `make_holdout.py`, `queries_holdout.json` | 8-2 검증용 질의 40개(마지막에 한 번만 평가) |
| `repeat_eval.py` | 반복 장애 적중 평가(아래 절) |
| `type-rules.md`, `type_eval.py` | 14-2 이벤트 유형 섞임: 시험 방법과 채택 기준(결과 전에 정함), 평가 스크립트 |
| `link-rules.md`, `link_pairs.json`, `link_eval.py` | 15번 카드 연결(같은 주제 판단)과 자동 병합: 시험 방법·채택 기준(결과 전에 정함), 합성 결정 문장 쌍, 평가 스크립트 |
| `link_eval_v2.py` | 15번 개정 2: 결정 문장만 비교하고, 실제 카드처럼 긴 본문 조건에서 새 평가용 토픽 21~30으로 시험 |
| `run_explain.py` | `check_plan` 끝에서 끝까지 평가 (실제 Gemini·Claude 호출) |
| `org-change-rules.md`, `org_change_cases.json`, `org_change_eval.py` | 12번 조직 변동 RAG·LLM(근거 카드 찾기·발령 문장 정리·요약 설명문): 시험 방법·통과 기준(결과 전에 정함), 합성 데이터(카드 16장·질의 28개·발령 문장 38개), 평가 스크립트 `python org_change_eval.py [basis\|parse\|describe\|all]`, 결과 `results/org_change_eval.json` |
| `results/` | 위 스크립트의 결과 |

## 실행
`dense`·`hybrid`는 임베딩 API를 쓴다. `backend/.env`의 `MEMORY_LLM_*`·`MEMORY_EMBED_MODEL`(없으면
`LLM_*`·`EMBED_MODEL`)을 읽고, 만든 벡터는 `backend/.data/eval_vectors.db`에 저장해 다시 쓴다.
**무료 임베딩은 하루 1000건 한도가 있다.** 620장 평가는 새로 받는 임베딩이 약 700건이고, 이미 받은
벡터가 있으면 0건이다. `run_all.sh`의 초기화 옵션은 `.data/*.db`를 지우므로 벡터도 사라진다.

```bash
cd backend
uv run python domains/archive/eval/run_eval.py dice 620
uv run python domains/archive/eval/compare.py 620
```

> 현재 상태: 평가 스크립트는 `results/`의 같은 이름 파일을 덮어쓴다. `run_eval.py`를 부르는
> `model_compare_search.py`도 `results/<방식>_<카드 수>.json`(예: `dense_620.json`)을 새로 쓰므로, 기록된 결과를
> 남기려면 먼저 백업한다. `run_eval.py`의 설정 읽기(`load_env`)는 `backend/.env` 값이 프로세스 환경변수보다
> 우선한다.

> 참고: 평가의 "환불 남용" 유형은 당시 총괄이 받던 재무 이상 환불 신호(`finance:repeat_refund`)다. 재무 AI가 쿠폰·환불
> 감사를 하지 않게 되어(#393) 총괄은 이제 이 신호를 받지 않는다. 기록된 결과(`results/`)와 맞추려고 평가 데이터는
> 바꾸지 않았다. 환불 유형 수치는 지난 평가의 기록으로만 읽는다.

## 규모
1000장 평가는 규모를 정하려는 용도로 한 번만 돌렸다(620장과 사실상 같은 결과). 이후 평가는 620장까지만 쓴다.

## 반복 장애 적중 평가 (`repeat_eval.py`)

같은 유형의 장애가 다시 났을 때 `find_similar_cases`가 같은 유형의 과거 사건을 찾는지 본다. 결제 실패,
결제 지연, 환불 남용 3유형의 과거 사건 15장(해결 12 + 미해결 3)을 쌓고 질의 19개(총괄이 실제로 보내는
글 3, 사람이 쓴 말투 12, 상관없는 글 4)를 보냈다. 운영 설정 그대로이고(코사인 0.71, LLM 검증 없음) 이 평가로
값을 조정하지 않았다. 임베딩은 카드 15장과 질의 19개만 불렀다.

| 항목 | 결과 |
|---|---|
| 같은 유형이 1위 (유형이 있는 질의 15개) | 14개 (결과가 나온 14개 중 14개 모두 정답) |
| 결과가 없었던 질의 | 1개 ("결제가 서버 오류로 자꾸 실패해요", 기준 0.71 미만) |
| 상위 3개에 다른 유형이 섞인 질의 | 0개 |
| 총괄이 보내는 글 3개 | 3개 모두 같은 유형 1위 (유사도 0.74~0.85) |
| 상관없는 질의 4개 | 4개 모두 결과 없음 |

- 이 데이터는 합성이고 질의의 정답 유형은 작성자(Claude)가 정했다(사용자 확인 전). 질의가 15+4개뿐이라
  비율은 참고 수준이며 운영 성능이 아니다.
- 총괄이 보내는 글은 제목과 부품뿐이라 유형 구분은 지표 이름(`error_rate_5xx`, `p95_latency_ms`)에 기댄다.
- 결과: `results/repeat_eval.json`.

> 현재 상태: 총괄이 보내는 질의는 지금 이슈 제목이고 `event_type`을 따로 보낸다. `find_similar_cases`는 하한을
> 넘는 후보를 같은 유형·해결 기록·처리 방식·유사도 순으로 고른다(#937에서 해결 기록·처리 방식 순서 추가).
> 그래서 다시 돌리면 위 순위와 다를 수 있다. 총괄이 과거 처리를 다시 하는 유사도 하한은 0.95다(#1664). 이
> 기준을 지금 조건에서 잰 평가 결과는 `results/`에 없다.

## 이벤트 유형 섞임 평가 (14-2, `type_eval.py`)

14번 시연에서 결제 지연 이벤트가 같은 유형 카드가 없을 때 결제 실패 카드를 74%로 찾아 반복으로 잡혔다.
`type-rules.md`에 결과 전에 적은 방법대로 A(14번까지의 제목), B(읽기 쉬운 제목), C(B + 유형 표시)를 시험했다.
카드 15장, 질의 19개, 임베딩 텍스트 66건(A 34, B 32, C는 B의 벡터를 재사용해 0), Claude 호출 없음.
운영 설정 그대로(코사인 0.71)이고 이 평가로 값을 조정하지 않았다.

| 항목 | A | B | C |
|---|---|---|---|
| S1 같은 유형이 1위 (유형 있는 질의 15개) | 13 | 15 | 15 |
| S1 결과 없음 | 2 | 0 | 0 |
| S1 상위 3개에 다른 유형이 섞임 | 0 | 0 | 0 |
| S1 상관없는 질의 4개 중 결과 없음 | 4 | 4 | 4 |
| S2 같은 유형 카드가 없을 때 잘못된 추천 (15개 중) | 2 | 5 | **0** |
| S2 다른 유형 카드가 보인 질의 (15개 중) | 2 | 6 | 6 (모두 "다른 유형" 표시) |

- 채택 기준 1(A → B): 같은 유형 1위 13 → 15, 결과 없음 2 → 0, 상관없는 질의 4/4 → **충족**.
- 채택 기준 2(B → C): S2 잘못된 추천 0, S1 같은 유형 1위 15 ≥ 15, 상관없는 질의 4/4 → **충족**.
- 읽기 쉬운 제목(B)은 같은 유형을 더 잘 찾지만 다른 유형도 더 많이 끌어온다(S2 잘못된 추천 2 → 5).
  유형 표시(C)가 그 부작용을 없앤다. C는 다른 유형 카드를 빼지 않고 "다른 유형"으로 표시하며, 추천에는
  쓰지 않는다.

한계
- 합성 데이터이고 카드 15장·질의 19개라 비율은 참고 수준이다. 정답 유형은 Claude가 정했다(사용자 확인 전).
- A는 14번 평가와 거의 같은 조건이지만 미해결 카드 문구가 달라 같은 유형 1위가 14번의 14가 아니라 13이다.
- 환불 남용의 사람 말투 질의 일부는 새 제목과 거의 같은 문장이라 B·C에 유리하다.
- S2는 카드를 새로 만들지 않고 상위 10개에서 해당 유형의 카드를 빼는 방식이다.
- 새 지표 코드는 유형을 알 수 없어(None) 비교하지 않는다. 그 경우 이 개선이 작동하지 않는다.
- 결과: `results/type_eval.json`.

> 현재 상태: C가 코드에 있다(카드의 `event_type`, 응답의 `same_type`, 총괄 추천에서 다른 유형 제외). 그 뒤
> 정렬에 해결 기록·처리 방식 순서가 더해졌다(#937).

## 카드 연결과 자동 병합 평가 (15번, `link_eval.py`) — 개정 전(v1, 아래 개정 2 참고)

새 결정이 옛 결정과 같은 주제인지(대체 후보) 판단하는 부분을 글자 겹침(Dice 0.5)에서 임베딩 코사인(Dense)으로 바꿨다.
`link-rules.md`에 결과 전에 적은 방법대로 합성 결정 문장 20토픽(개발용 1~10, 평가용 11~20)을 시험했다.
임베딩 텍스트 94건, Claude 호출 29회(상한 60). 정답 라벨은 Claude가 정했다(사용자 확인 전).

| 항목 (평가용 32쌍) | Dice 0.5 (현재) | Dice (개발용으로 조정) | Dense (코사인 0.7786) |
|---|---|---|---|
| 정확도 | 50.0% | 90.6% | **96.9%** |
| 정밀도 | 100% | 90.5% | 100% |
| 재현율 | 20.0% | 95.0% | 95.0% |

- 채택 기준 1(Dense 정확도 ≥ Dice 0.5): 충족. 현재 규칙은 표현이 바뀐 같은 결정을 거의 못 찾는다(재현율 20%).
- 개발용 쌍으로 값을 조정한 Dice도 Dense보다 낮다(90.6% vs 96.9%). 쌍이 적어 차이는 참고 수준이다.
- 자동 병합 구간(코사인 0.8351 이상 그리고 LLM이 같은 결정이라 판정): 평가용 중복 10쌍 중 6쌍 자동 병합, **잘못 병합 0건**. 나머지 중복 4쌍은 사람 승인 후보.
  내용이 바뀐 `update` 9쌍(코사인 하한 이상)은 병합이 아니라 기존 대체 규칙으로 간다. 채택 기준 2(개발용·평가용 잘못 병합 0건): 충족.
- LLM 판정(같은 결정/내용이 바뀜/별개) 하한 이상 19쌍 중 19쌍 일치. 코사인만으로 자동 병합했다면 `update` 1쌍(코사인 0.844)이 잘못 병합됐고 LLM 확인이 막았다.
- 대표 제목 제안 10묶음 모두 검증 통과(인용 카드가 묶음 안에 있음).

한계
- 합성 문장 80개, 쌍은 개발용·평가용 각 32개라 비율은 참고 수준이다. 개발용에서는 Dense가 100%로 완전히 갈렸다.
- `duplicate`와 `update`의 경계는 사람이 다르게 볼 수 있다(숫자는 같고 조건만 바뀐 경우 등).
- 이벤트 기록 카드(`incident`)는 대상이 아니다.
- 결과: `results/link_eval.json`.

## 카드 연결과 자동 병합 평가 개정 2 (15번, `link_eval_v2.py`)

로컬 시연에서 평가에서 코사인 0.836이던 쌍이 실제 카드에서는 0.81~0.83이 나와 자동 병합 기준에 못 미쳤다.
평가용 카드는 이유 한 줄의 짧은 본문이었고 실제 카드 본문에는 카드마다 다른 LLM 교훈 문단이 붙기 때문이다
(같은 쌍: 결정 문장만 0.906, 짧은 본문 0.840, 긴 본문 0.827).
`link-rules.md` 5장에 결과 전에 적은 대로 같은 주제 판단을 **결정 문장만 비교**하도록 바꾸고(카드마다 다른
문단의 영향 제거), 카드 본문에 교훈 문단을 붙여 실제 조건으로 다시 시험했다. 개발용은 토픽 1~20(이미 본 데이터),
평가용은 새로 쓴 토픽 21~30(처음 보는 쌍)이다. 임베딩 텍스트 180건, Claude 호출 29회. 정답 라벨은 Claude가 정했다(확인 전).

| 항목 | Dice 0.5 (현재) | v1 (카드 전체 글) | **v2 (결정 문장만)** |
|---|---|---|---|
| 개발용 76쌍 정확도 | 52.6% | 98.7% | **100%** |
| 평가용 32쌍 정확도 | 43.8% | 93.8% | **96.9%** |
| 평가용 정밀도 | 100% | 95.0% | 100% |
| 평가용 재현율 | 10.0% | 95.0% | 95.0% |

- 기준값(개발용에서만): 같은 주제 코사인 하한 0.8184, 자동 병합 0.9101(개발용 비중복 쌍 최대 0.905 + 0.005).
- 채택 기준 (1) 평가용 v2 ≥ Dice, (2) 개발용 v2 ≥ v1, (3) 개발용·평가용 잘못 병합 0건: 모두 충족.
- 자동 병합(코사인 ≥ 0.9101 그리고 LLM이 같은 결정이라 판정): 평가용 중복 10쌍 중 6쌍 자동, 4쌍은 사람 승인, **잘못 병합 0건**.
  내용이 바뀐 1쌍(코사인 0.913)은 코사인만으로는 자동 병합 기준을 넘었지만 LLM이 "내용이 바뀜"으로 막았다.
- LLM 판정 하한 이상 19쌍 중 19쌍 일치, 대표 제목 10묶음 모두 검증 통과.
- v2는 결정 문장끼리만 비교하므로 카드 본문(이유·교훈 길이)에 따라 값이 흔들리지 않는다. 실제 LLM 교훈은 평가에서 붙인
  문단보다 변화가 크지만 v2는 그 문단을 쓰지 않는다.

한계: 합성 문장 120개, 평가용 쌍 32개라 비율은 참고 수준이다. 시연에서 문제가 나온 쌍(토픽 1)은 개발용에 들어 있다.
자동 병합 기준이 높아져(0.9101) 시연의 "서비스 배포 시간…" 쌍(0.906)은 여전히 사람 승인으로 간다. 기준 근처의 쌍은
사람이 보는 쪽으로 틀리게 되어 있다. 결과: `results/link_eval_v2.json`.

> 현재 상태: 지금 코드(`cards/link.py`)는 v2다(같은 주제 0.8184, 자동 병합 0.9101). `link_eval.py`(v1)는 코드의
> `topic_scores`를 부르므로, 지금 다시 돌리면 결정 문장 비교로 점수를 내고 `results/link_eval.json`을 덮어쓴다.

## 임베딩 모델 비교 (고객지원 제안, #소통 2026-11-27, `model_compare_search.py`/`model_compare_report.py`)

고객지원(병환)이 회사 기억 검색(data 소재↔상품 연결)을 4개 임베딩 모델로 비교한 뒤, 같은 방식을
9번 카드 검색에도 적용해 달라는 제안이 있었다. 새 골든셋·채점 로직을 만들지 않고 `run_eval.py`의
`dense` 방식을 그대로 재사용한다.

```bash
cd backend
# 모델마다 한 번씩 (MEMORY_EMBED_MODEL 등은 backend/.env 또는 process env)
MEMORY_EMBED_MODEL=gemini-embedding-001 \
  uv run python domains/archive/eval/model_compare_search.py gemini-embedding-001

MEMORY_EMBED_MODEL=text-embedding-3-large MEMORY_EMBED_BASE_URL=https://api.openai.com/v1 MEMORY_EMBED_API_KEY=sk-... \
  uv run python domains/archive/eval/model_compare_search.py text-embedding-3-large

# 비교표 (모델 · test 재현율@1·@5 · MRR · 오연결률)
uv run python domains/archive/eval/model_compare_report.py gemini-embedding-001 text-embedding-3-large
```

- 벡터 캐시(`backend/.data/eval_vectors.db`)는 글 해시+모델 이름으로 저장하므로 모델을 바꿔도 안전하다.
- 결과는 `results/model_compare/search_<라벨>.json`에 모델별로 따로 쌓인다(기존 `results/dense_620.json`은
  건드리지 않음).
- 이 세션(클라우드 샌드박스)에는 실제 임베딩 API 키가 없어 배선만 `dense-mock`으로 확인했다
  (`uv run python domains/archive/eval/model_compare_search.py wiring-test 120 dense-mock`). 실제 비교 숫자는
  `.env`에 키가 있는 로컬 PC에서 위 명령으로 내야 한다.
- 15번 카드 연결(중복 판단)은 아래 절(`model_compare_link.py`)로 같은 비교를 한다.

## 임베딩 모델 비교 — 카드 연결/중복 판단 (준하 제안, #소통 2026-11-27, `model_compare_link.py`/`model_compare_link_report.py`)

준하 제안의 "아카이브 중복 결정 판단"(1순위, 임베딩 문턱값 기준)과 "아카이브 같은 결정
판정"(3순위, LLM이 duplicate·update·related 3종을 가르는 정확도) 두 항목을 같은 스크립트·같은
결과 파일로 함께 비교한다(둘 다 `link_eval_v2.py` 결과에서 지표만 다르게 읽는다). `link_eval_v2.py`는
위 카드 검색과 달리 임베딩과 Claude 중복 판정 호출이 모두 실제 호출이라(`run_eval.py`의
`dense-mock` 같은 무호출 경로가 없다), 그 스크립트를 고치지 않고 서브프로세스로 그대로 돌린 뒤
고정 출력(`results/link_eval_v2.json`)을 모델별 라벨을 붙여 복사하는 방식으로 감쌌다.

```bash
cd backend
# 모델마다 한 번씩 (MEMORY_EMBED_MODEL 등은 backend/.env 또는 process env, HR_LLM_*는 판정용 Claude 호출)
MEMORY_EMBED_MODEL=gemini-embedding-001 \
  uv run python domains/archive/eval/model_compare_link.py gemini-embedding-001

MEMORY_EMBED_MODEL=text-embedding-3-large MEMORY_EMBED_BASE_URL=https://api.openai.com/v1 MEMORY_EMBED_API_KEY=sk-... \
  uv run python domains/archive/eval/model_compare_link.py text-embedding-3-large

# 비교표 (모델 · test 정확도 · 정밀도 · 재현율 · 3종 판정 정확도 · 잘못 병합)
uv run python domains/archive/eval/model_compare_link_report.py gemini-embedding-001 text-embedding-3-large
```

- 결과는 `results/model_compare/link_<라벨>.json`에 모델별로 쌓인다(기존 `results/link_eval_v2.json`은
  매번 덮어써지므로, 비교가 끝나면 그 파일은 마지막에 돌린 모델의 결과일 뿐이다).
- 모델 하나 돌릴 때마다 Claude 중복 판정(최대 60회)·제목 제안 호출이 들어가 과금된다.
- 이 세션(클라우드 샌드박스)에는 임베딩 키가 없어 실제 비교는 못 돌렸다. 대신 키 없이 실행하면
  `link_eval_v2.py`가 `AssertionError: 임베딩 설정이 없다`로 깔끔하게 실패하고 `model_compare_link.py`가
  그 실패를 그대로 전달하며 결과 파일을 만들지 않는 것까지만 확인했다(배선 확인의 한계). 실제 비교 숫자는
  `.env`에 키가 있는 로컬 PC에서 위 명령으로 내야 한다.

## 조직 변동 RAG·LLM 평가 (12번, `org_change_eval.py`)

조직 변동 화면의 세 기능을 `org-change-rules.md`에 결과 전에 적은 방법과 통과 기준으로 시험했다(임시 DB, 실제 임베딩·LLM,
합성 데이터, 정답 표시는 Claude가 달았고 사람이 확인하지 않았다). 임베딩 텍스트 44건, LLM 호출 78회.

| 기능 | 핵심 결과 | 기준 |
|---|---|---|
| 9번 근거 카드 찾기 | 정답이 상위 3장 안 20/20, 답 없는 질의 무응답 7/8, 기각 표시 20/20 | 80% / 75% / 100% |
| 10번 발령 문장 정리 | 5칸 모두 정확 22/22, 경고 없는 오류 통과 0건, 주입 지시대로 바뀜 0건, 거짓 경고 0/18 | 85% / 0 / 0 / 10% |
| 11번 요약 설명문 | 없는 숫자 0건, 금액 언급 0건, 팀 이름 24/24, 기본 문장 대체 0/24 | 0 / 0 / 100% / 보고만 |

기준 10개를 모두 충족했다. 한계와 세부(9번에서 정답 0.724와 오탐 0.733이 겹침, 11번의 대체 장치가 한 번도 작동하지 않음,
첫 실행이 스크립트 오류로 멈춘 일)는 `org-change-rules.md` 6장에 있다. 표본이 작고 카드가 짧은 합성 문장이라
운영 성능으로 말할 수 없다.

> 현재 상태: 위 파일들(`org-change-rules.md`, `org_change_cases.json`, `org_change_eval.py`,
> `results/org_change_eval.json`)은 이 폴더가 아니라 `domains/hr/eval/`에 있다. 9번 근거 카드 검색은 지금
> 아카이브의 `find_similar_decisions`가 하고, 스크립트의 9번 단계는 분리 뒤 실행되지 않게 막혀 있다(#1989).
