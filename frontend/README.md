# AXcellent 화면

화면은 항상 실제 백엔드(`backend/`, 실제 모드)에 붙어서 돌아요. 녹화본으로 도는 데모는 없어요.

- 백엔드를 켠 뒤 `backend/`에서 `bash scripts/run_web.sh`로 띄워요 (http://localhost:3090). 진짜 토큰은 번들에 들어가지 않고, 개발 서버 프록시가 자리표시자를 진짜 토큰으로 바꿔 붙여요(`token-proxy.ts`). 로그인 세션 토큰은 그대로 넘겨요. 번들 검사: `npm run check:bundle-tokens`. 처음 만든 곳은 [NYejin/axcellent-demo](https://github.com/NYejin/axcellent-demo)예요.
- AI 화면은 [ax-frontend](https://github.com/ax-company-hq/ax-frontend) `dashboard-web`(캣북스 대시보드, dev `c1eb44a`)에서 옮겨 왔어요. 캣북스 대시보드는 없앨 예정이고, AI 7개는 여기서 관리해요 (아래 "AI 7개").

## 보여 주는 구조

부서는 코드에 두지 않아요. 부서 안에 있던 기능을 **서비스** 하나하나로 꺼냈어요. 서비스는 **모두 필수**라 회사가 고르지 않아요(꺼진 서비스를 건너뛰는 흐름을 두지 않으려고). 고객사 계정은 **시스템 관리자 하나**이고, 모든 서비스가 메뉴에 보여요.

```
┌──────────── 고객사 사내망 (폐쇄) ─────────────────────────┐
│  [로그인] → 모든 서비스가 메뉴에 보임                        │
│  [DejaFix] 현재 장애(데이터만) · PC·서버 연결 (IP로 등록)   │
│  [회사 서비스 연결] ── URL·API·키 ──→ 캣북스 온라인 서점     │
└───────────────────────────────────────────────────────────┘
  우리는 서버 없이 프로그램만 제공해요. 데이터는 회사 안에만 있어요.
```

| 서비스 | 만든 쪽 | 주소 |
| --- | --- | --- |
| 장애 대응 (현재 장애만, DejaFix 데이터) | DejaFix | `/infra` |
| PC·서버 연결 | DejaFix | `/hosts` |
| 고객 문의 | AXcellent | `/inquiry`, `/console`, `/support`, `/voice`(고객의 소리: 고객 아이디어를 모아 기획에 넘김) |
| 클레임·보상 | AXcellent | `/claims`, `/queue`, `/settlements`(판매자 정산: 정산금 계산·묶음 지급 승인 요청·보류 큐. 재무 ③은 같은 표를 보기만 함) |
| 리뷰·지식 | AXcellent | `/reviews`, `/kb` |
| 공지·쿠폰 | AXcellent | `/marketing` |
| 재무 관리 | AXcellent | `/finance`(장애 사건 재무), `/finance/daily`(평상시 재무 업무) |
| 데이터 분석 | AXcellent | `/data` |
| 장애·업무 기록 (아카이브 AI) | AXcellent | `/archive/incidents`(장애 기록: 총괄 AI가 처리한 이슈와 해결 내용, 보기 전용), `/ops`(업무 기록: 회사의 결정, 계획 비교) |
| 에이전트 평가 (인사 AI) | AXcellent | `/agent-eval` |
| 조직 변동 (인사 AI) | AXcellent | `/org` |
| 요청·기획서 | AXcellent | `/planning` |
| 개발·배포 | AXcellent | `/dev` |
| 총괄 AI·사건 | AXcellent | `/orchestrator` |
| 안전규칙 AI (기본 포함, 끌 수 없음) | AXcellent | `/safety` |
| 기본 포함: AI 대화방·AI 오피스 | AXcellent | `/agents/chat`, `/agents/office` |
| 시스템 관리: 회사 연결·회원·서버 관리·도구 연결 | AXcellent | `/system/connect`, `/system/members`, `/system/tools` |
| 메인(로그인 전 서비스 카탈로그) | — | `/` → 로그인 버튼 → `/login` |
| 관제 센터(AXcellent 운영팀 전용): 전체 현황·고객사·**서비스 관리**(버전·배포)·장애·사건·AI 품질·비용·사용량·**연결 키 발급** | AXcellent | `/control/login` → `/control/…` (계정 `?as=axc`) |
| 처음 설정(설치 직후 한 번): 연결 키 → 시스템 관리자 계정 → 회사 정보 → 연결 | AXcellent | `/setup` (`/login?company=none`에서 시작) |
| AXcellent 연결(고객사 시스템 관리자): 연결된 회사 정보 보기·고치기·끊기, 다른 키로 다시 연결 | AXcellent | `/system/connect` |
| 사내 PC 연결(고객사 시스템 관리자): 에이전트 설치 명령 → Zabbix 등록 → DejaFix 인식 | DejaFix | `/system/hosts` |

- 서비스 목록과 서비스마다 맡은 AI는 `src/demo/services.ts`에 있어요.
- 연결 흐름: AXcellent 운영팀이 관제 센터에서 연결 키를 발급(키에는 회사 정보 없음) → 고객사가 처음 설정에서 키 확인 → 시스템 관리자 계정 만들기 → 회사 정보 입력 → 연결. 회사 연결 전에는 시스템 관리자만 AXcellent 연결 화면을 열 수 있어요. 상단 "AXcellent with ○○"가 연결된 회사를 따라가고, 끊으면 회사 이름이 빠져요.
- 관제 센터는 우리 팀원만 쓰는 화면이라 고객사 로그인 화면에는 운영팀 계정이 나오지 않아요.
- 고객사 계정은 **시스템 관리자**(`admin`) 하나예요. 직무별 예시 계정(인프라·CS·재무 등)은 없앴고, 예전 `?as=infra` 같은 링크는 시스템 관리자로 들어가요. 오른쪽 위 계정 메뉴에는 로그아웃만 있어요.
- 화면 모양은 DejaFix common-frontend(보라 사이드바, 인디고, 각진 모서리) 하나만 써요.

## AI 7개

예전 캣북스 대시보드에 있던 AI를 전부 AXcellent로 옮겼어요. 캣북스에는 쇼핑몰(shop-web)만 남아요. 안전 관문·회사 기억은 화면 없이 뒤에서 도는 서버라 넣지 않았고, 인프라는 DejaFix가 맡아요.

| AI | AXcellent 서비스 | 부르는 서버 (ax-backend) |
| --- | --- | --- |
| 총괄 AI | 총괄 AI·사건 | orchestrator 8000, 판매 서버 관리 읽기 중계(dashboard-api 8020 `/api/dashboard/shop/*`) |
| 고객지원 AI | 고객 문의 / 클레임·보상 / 리뷰·지식 | dashboard-api 8020 |
| 재무 AI | 재무 관리 | finance 8105, safety 8001 |
| 데이터분석 AI | 데이터 분석 | data 8106 |
| 아카이브 AI | 장애·업무 기록 | decisions 8114, dashboard-api 8020 (장애 기록의 이슈 목록은 총괄 화면과 같은 데이터. AI 대화방 직접 대화는 `/archive-api`) |
| 인사 AI | 에이전트 평가 / 조직 변동 | dashboard-api 8020, org 8124 (AI 대화방 직접 대화는 `/hr-api`). 인수인계는 화면에서 접었고 백엔드 코드만 남아 있어요 |
| 마케팅 AI | 공지·쿠폰 | 아직 없음 (화면 안 시연 데이터) |
| 기획 AI · 개발 AI | 요청·기획서 / 개발·배포 | planning 8101, dashboard-api 8020 |

왼쪽 메뉴는 **AI가 상위 탭**이고, 그 AI가 맡은 서비스가 하위 탭이에요 (예: 고객지원 AI → 고객 문의 → 상담 콘솔). 서비스는 모두 보여요. 맨 위는 시스템 관리 메뉴이고, AI가 맡지 않은 장애 대응·PC·서버 연결과 AI 대화방·AI 오피스는 구분선 아래에 있어요.

## 데이터는 어디서 오나

- 모든 AI 화면은 실제 모드 백엔드(`backend/scripts/run_all.sh`)를 불러요. 백엔드가 꺼져 있으면 어느 서버가 꺼졌는지 안내해요.
- 실제 데이터 출처가 아직 없는 화면(리뷰·지식의 후기 관리·지식베이스)은 "준비 중"으로 표시하고 빈 상태로 둬요. 예시 데이터를 만들지 않아요.
- PC·서버 연결 화면의 데이터는 브라우저(localStorage)에만 저장돼요.

## 실행

```bash
# 백엔드 (다른 터미널)
cd backend && uv sync --all-packages && bash scripts/run_all.sh
# 화면: 실제 모드 토큰과 함께 개발 서버를 켠다
cd backend && bash scripts/run_web.sh   # http://localhost:3090
```

`frontend/`에서 `npm run dev`로 바로 켜도 되지만, 그러면 토큰이 없어 쓰기 버튼·데이터 AI 지표가 꺼져요.

## 실제 AI 백엔드에 붙이기

주소를 바꿀 때만 `.env.example`을 `.env`로 복사해서 고쳐요. 토큰은 보통 `run_web.sh`가 넣어요.

- 총괄·데이터 AI·DejaFix는 CORS가 없어서 개발 서버 프록시(`/orch`, `/data-a2a`, `/dejafix-api`)로 불러요 (`vite.config.ts`).
- 총괄과 DejaFix 백엔드는 둘 다 기본 포트가 8000이라, 같이 띄울 때는 한쪽 포트를 바꾸고 `ORCHESTRATOR_PROXY_TARGET`이나 `DEJAFIX_PROXY_TARGET`을 맞춰요.

## 데이터 분석 화면 확인 방법

데이터 분석 화면(`/data`)은 녹화본 없이 실제 모드 백엔드(`backend/`)의 값만 보여 줘요. 사건이 없으면 빈 상태 안내가 나오고, 예시 숫자는 만들지 않아요.

1. 백엔드를 실제 모드로 켜요 (Docker 필요. LLM 설정은 `backend/.env`나 레포 맨 위 `.env`. 없으면 LLM을 쓰는 skill이 규칙 기반 대체 답을 내요. 데이터 분석 숫자는 LLM 없이 계산돼요)
   ```bash
   cd backend
   uv sync --all-packages
   bash scripts/run_all.sh        # 끄기: bash scripts/run_all.sh stop
   ```
   - 포트 8000~8122를 써요. 시작할 때 이 포트를 쥔 프로세스를 끄기 때문에, 8000에 DejaFix를 띄워 뒀다면 DejaFix를 다른 포트(예: 18000)로 옮겨 두세요
   - 캣북스 판매 서버(shop-api)는 AXcellent가 띄우지 않아요. 캣북스 레포 [`Catbooks-demo/catbooks-demo`](https://github.com/Catbooks-demo/catbooks-demo)에 있고 따로 배포해요. AXcellent는 주소(`AX_SHOP_API_URL` 또는 회사 연결)·연결 키·웹훅으로만 붙어요
   - 로컬에서 판매 서버가 필요하면 캣북스 레포를 따로 클론해 8010에 띄워요(`backend/README.md` "캣북스 판매 서버"). `run_all.sh`는 `AX_SHOP_API_URL`을 기본 `http://127.0.0.1:8010`으로 넘겨서 그대로 붙어요. 다른 주소면 `AX_SHOP_API_URL`이나 회사 연결 화면에서 바꿔요
2. 화면을 켜요. `backend/.data/web.env`의 토큰을 읽어 개발 서버(3090)를 켜요. 3090에 다른 개발 서버가 떠 있으면 먼저 꺼요
   ```bash
   bash scripts/run_web.sh        # backend/ 에서
   ```
3. 장애 사건을 만들어요. 쇼핑몰에 결제 장애를 주입하면 주문 결제가 5xx로 실패하고, 쇼핑몰 감시가 20초 넘게 이어진 실패를 재서 `shop.degraded`를 내요. 총괄이 그걸 받아 사건을 열고 데이터 AI가 영향 분석·복구 확인·처리 시간 요약을 해요
   ```bash
   # backend/ 에서. 주입은 admin 토큰만 돼요 (값은 출력하지 않음)
   # SHOP_API_URL=<판매 서버 주소, 로컬이면 http://127.0.0.1:8010> SHOP_ADMIN_TOKEN=<캣북스 관리자 토큰> 을 둘 다 앞에 붙여요(하나라도 없으면 멈춰요)
   bash scripts/shop_fault.sh failure
   # 30초쯤 기다린 뒤 해제하면 shop.recovered로 복구 확인이 이어져요
   bash scripts/shop_fault.sh clear
   ```
   - 감지 시간은 캣북스 쪽 `SHOP_DEGRADED_SUSTAIN_S`(시연 값 20초)와 `SHOP_MONITOR_INTERVAL_S`(5초)로 정해져요
4. http://localhost:3090/data 를 열어요. 왼쪽 사이드바 "데이터분석 AI > 데이터 분석"의 하위 탭 3개: **장애 영향 분석**(`/data`, 장애 사건 데이터 + 아래 리포트), **운영 지표**(`/data/ops`, 평상시 지표 · 복구 속도 · AI 단독 처리율), **트렌드&콘텐츠**(`/data/trend`)예요. 장애 영향 분석에 사건이, 운영 지표에 복구 시간·자동 처리율이 나와요. 옛 주소(`/data#daily`·`#report`·`#trend`·`#trend/<단계>`)는 새 주소로 옮겨 줘요. 사건을 하나 더 만들면 1차·2차 복구 시간이 비교돼요
5. **트렌드&콘텐츠 탭**(`/data/trend`, 검색어 급상승 `trend_scan`): 장애 주입 없이 데이터 AI 서버(8106)와 네이버 키(`backend/.env`의 `NAVER_HUB_CLIENT_ID`·`NAVER_HUB_CLIENT_SECRET`)만 있으면 돼요. 트렌드만 볼 때는 `bash scripts/run_all.sh --only data` + `bash scripts/run_web.sh`로 충분해요
   - **하위 탭**(2026-11-20 v3) = 감지 → 분석 의뢰 → 인사이트 → 기획 전달 → 성과 + 탭 줄 오른쪽 끝 "⚙ 데이터 출처"(정의는 `src/lib/contentLoop.ts` 한 곳): `/data/trend#detect` · `#request`(분석 의뢰) · `#recommend`(인사이트: 필터 `?from=report|brief` · 분석 의뢰 보고서 인사이트 카드(`ReportInsights.tsx`, 기획에 보내기 `trend_report_handoff`) · 인사이트 브리프(카드마다 기획 전달 칩) · 참고용 예시) · `#handoff`(기획 전달: 기획 AI 기록의 데이터 인사이트 사슬 `PlanningHandoff.tsx`, 탭 옆 진행 중 제안 수) · `#result`(성과, 탭 옆 단계 칩) · `#sources`. 예전 단계 줄(① 감지 → … ④ 성과)은 탭과 같은 내용이라 뺐어요. 옛 주소 `#trend/video`는 기획 전달, `#trend/campaign`·`#trend/feedback`은 성과로 가요.
   - **급상승 검색어**(2026-11-20 v3, 감지 → 검색, `RisingKeywords.tsx`): 하루 한 번 판정한 `keyword_trend` 저장분만 읽어요. 후보 출처 칩 · 동그란 단어 구름(`src/lib/wordOrb.ts`, 배수 큰 말이 가운데, 최대 24개, 라이브러리 없음) · 급상승 카드(작은 그래프 · 왜 · 우리 상품 · "이 키워드로 분석 의뢰") · 오르는 중 · 나머지 접힌 표. 예전 "검색 급상승 N개" 블록과 기본 `trend_scan`·`trend_candidates` 호출은 뺐고, "키워드 직접 판정"에 입력했을 때만 `trend_scan(groups)`를 불러요
   - **1 감지 화면 순서**(2026-11-05, 영상 탐색): 맨 위 한 줄 "오늘 가장 큰 화제"(`trend_popular` 1위) → **영상 탐색**(`src/components/data/VideoExplorer.tsx`, `video_explorer`) → 맨 아래 접힌 "검색 급상승 N개". `trend_popular`·`promo_concepts`는 `TrendScan`이 한 번 받아(`src/components/data/useSkill.ts`) 1단계와 2단계가 같이 써요
   - 영상 탐색 컨트롤 한 줄: [숏 | 롱] · 기간 칩(1일·3일·7일) · 정렬(조회순·구독자 대비·좋아요순) · 카테고리 칩(서버 `categories` 순서, 개수 = 그 칸 `count`). 길이·기간·정렬은 서버에 보내고(정렬은 서버), 카테고리는 비워 보내 모든 칸을 한 번에 받아 칩으로 골라요. 숏·롱은 서버가 나눠요(화면에서 길이를 판단하지 않음)
   - 숏은 세로 썸네일(9:16) 그리드, 롱은 가로 썸네일(16:9) 그리드(`ThumbImage` `wide`). 카드: 썸네일 · 순위 · 제목 2줄 · 채널 · 큰 조회수 · 작게 좋아요·구독자 대비·올린 지 얼마(`published_at`) · 칩 하나(서버 `ad_usable`·`caution_types` 그대로, 모르면 칩 없음). 누르면 `video_url` 새 탭
   - 그 칸 영상 수가 서버 `min_per_cell`보다 적으면 카드 자리에 서버 이유(`shortage_reason`) 한 줄. "많이 붙는 태그"는 `trend_popular` 같은 이름 칸 주제 중 `origins`에 `youtube_tag`인 것
   - 고른 조건은 주소에 남겨 새로고침해도 유지해요: `/data/trend#detect?len=short&p=7d&sort=views&cat=<카테고리>` (`?` 뒤는 탭 판단에 쓰지 않음, `trendTabFromHash`)
   - 1단계 급상승은 그래프 없이 맨 아래 접힘 안 한 줄 목록: 주제 · "평소의 N배"(서버 배수) · "광고 재료 아님" 칩(재료에서 뺀 주제거나 추천 안 함 분류일 때만, 서버 이유) · 판정에 쓴 마지막 날 (배수 큰 순). "YouTube 지금 빨리 크는 영상"(`youtube_velocity`)은 1단계에서 뺐어요. 2 인사이트 하위 탭은 처음 열 때 그려요
   - 처음 열면 회사 기본 키워드(`backend/config/tenants/<회사>/trends.toml`)로 한 번 판정해요. 급상승 목록 아래 접힌 "키워드 직접 판정"에 쉼표로 최대 5개 그룹을 적고 "판정"을 누르면 그 그룹만 봐요(그룹마다 네이버 1번). 6개 이상이면 서버를 부르지 않고 안내만 해요
   - 판정마다 서버가 급상승 그룹마다 설명 문장을 써서, 이 탭은 30초 새로고침을 따르지 않아요. "판정"·"다시 판정"을 누를 때만 다시 불러요
   - 기획 전달(예전 "넘김")은 기획 AI 상태(`GET /state`)의 proposals 중 데이터에서 온 것을 30초마다 읽어 사슬(데이터 보냄 → 기획 PROP-n → 기획안/확정 → 마케팅 → 성과)로 보여 줘요. 줄을 누르면 `/planning/proposals/<id>`
   - YouTube 후보(`trend_candidates`, #335): 입력을 비운 기본 판정은 "기본 키워드 + YouTube 인기 태그 후보(후보마다 네이버 판정)"예요. 급상승 후보는 같은 한 줄 목록에 나오고, 후보를 받지 못했으면 목록 아래 서버 이유 그대로. 직접 입력이면 YouTube 후보는 부르지 않아요
   - 모든 하위 탭 맨 위 **콘텐츠 루프** 띠(4단계, 하위 탭과 같은 이름, 단계 이름·담당·상태는 `src/lib/contentLoop.ts` 한 파일): 1단계 숫자는 이 탭이 이미 받은 trend_scan 응답의 급상승·평범·판정 불가 개수예요(다시 부르지 않아요, 아래 카드·목록과 같아야 해요). 응답이 없으면 "확인할 수 없음". 2~4단계는 숫자 없이 상태 칩만, 실제 데이터로 도는 단계(1·2·4)는 응답이 정상이면 파란 테두리
   - "카테고리별 지금 인기"(`trend_popular`, 계약 #411·#431·#470, `src/components/data/TrendPopular.tsx`): 칩에 마우스를 올리면 근거("YouTube 인기 영상 N개"·"인기 검색어 N위", 서버 값이 있을 때만)와 주의 이름. YouTube·인기 검색어 스냅샷 시각, 못 읽었으면 서버 이유 그대로. 모자란 칸은 서버 이유(`shortage_reason`). 예전 응답(by_category 없음)은 주제 분류별 묶음
   - **근거 표시**(2026-11-04, `src/components/data/Sources.tsx`): 숫자마다 어디서 왔는지 보여 줘요. 지금 인기 주제마다 YouTube 인기 차트 영상 수와 영상 링크·Google 인기 검색어 순위·조회수 스냅샷 비교, 영상마다 출처(인기 차트 / 카테고리 검색 보충)와 올린 날, 급상승마다 네이버 데이터랩 마지막 날 값 ÷ 평소 값(전 56일 중앙값, 상대값)과 YouTube·인기 검색어 근거, 기획안 초안마다 빌린 트렌드 출처·숏츠 형식 표본 링크(`shorts_stats`)·상품(shop-api). 각 응답이 부른 API는 접힌 "근거 · 불러온 곳"(서버 `evidence.queries`·응답 시각). 값은 이미 받은 응답 그대로이고 따로 부르지 않아요. 주제 영상 중 칸의 조회수 상위 목록에 없는 영상은 제목을 몰라 "영상 N"으로 링크해요
   - **데이터 출처 하위 탭**(2026-11-04, `#sources`, 루프 4단계와 별개로 탭 맨 끝, `src/components/data/DataSources.tsx`): 위 "회사 이해"(`domain_profile`: 업종·상품군(상품 수)·고객 축·분석 질문(칸마다 접힌 "근거 N개": 서버 `evidence` 원문 대조 문장과 출처 소개·상품 이름·카테고리 이름·상품 설명)·씨앗 키워드(근거 문장 접힘), 사람이 덮어쓴 칸 `overridden`은 노랑 "사람이 덮어씀" 칩, 근거가 없어 뺀 키워드 접힘) · 가운데 "수집 계획"(`source_plan`: 출처별 고른 이유·카테고리(확인 상태)·키워드·연령대 여부·예상 호출 수·할당량, 접힌 "확인 안 된 ID·뺀 값 N개", 출처별 할당량 쓸 양/상한, [계획 승인]은 꺼 둠 "승인 기능은 승인 절차 등록 후 열려요", 승인 상태는 서버 `approved`) · 아래 "출처 현황" 표(`data_sources`: 출처·주는 데이터·맞는 업종·연령·성별·상태(사용 가능 초록 / 키 필요 회색)·키 이름 `key_envs`(값은 응답에 없다)·키 필요면 수집 계획의 `unlocks`). 세 응답은 탭을 처음 열 때 받아요
   - **분석 의뢰 하위 탭**(2026-11-19, `#request`, 보고서는 `#request?id=<report_id>`, 루프와 별개로 성과와 데이터 출처 사이, `src/components/data/TrendRequest.tsx`·`TrendReportView.tsx`): 의뢰문 붙여 넣기(또는 접힌 "직접 정하기": 프리셋 `eco_beauty`·제품·타깃·결과물·경쟁사·키워드) → `trend_report_create` → 보고서(`trend_report_get`, 진행 중이면 섹션별 칩 + 5초마다 다시 읽기): 의뢰 요약 5칸(칸마다 출처) · 한 줄 결론 · 1 검색 · 2 해시태그 · 3 콘텐츠(인스타 레이더 카드 재사용 + 같이 뜬 밈) · 4 경쟁사 · 5 추천 콘티 4칸 · 근거와 한계·호출 수. 오른쪽 지난 의뢰(`trend_report_list`). "PDF로 저장"은 `window.print()`(보고서만 인쇄). skill이 없으면(403) "준비 중"
   - **2 인사이트 화면**(2026-11-04, `trend_insight_brief` 계약 `TrendInsightBriefOutput`, `src/components/data/InsightBrief.tsx`): 맨 위 인사이트 브리프. 카드마다 한 줄 인사이트 · 카테고리 · 광고 재료(초록 가능, 노랑 실존 이름·상표 주의, 회색 아님·판단 못 함 + 서버 이유) · 타깃 연령대(서버 1등 연령대·배수, 없으면 서버 이유)와 연령대별 배수 막대(브리프 `age_bands`, #556. 따로 부르지 않는다. "연령대끼리 양 비교 아님") · 연결 상품(없으면 서버 이유) · 잘 맞는 숏츠 형식 + 표본 수(고른 단계 `shorts_format_source`: 이 주제·같은 카테고리·전체 숏츠 통계) · 한계 · 접힌 "데이터 근거 보기"(YouTube·Google 인기 검색어·네이버 숫자와 링크, 없는 출처) · 접힌 "참고용 예시 N개"(`example_ideas`) · 작은 `insight_id`와 복사 버튼(기획팀이 제안에 적는 값). 응답에 없는 칸은 그리지 않아요. 루프 2단계 칩은 이 응답으로 정해요. 회사 관련 인사이트(`company_related`, #543)는 맨 위에 따로 묶고 연결 상품·시즌 근거(`evidence.season_*`, 서버 값)를 초록 상자로 강조해요. 나머지 인사이트는 그 아래 "그 밖의 인사이트". 분류 대기(`classification_pending`)는 회색 칩, 숏츠 형식에는 중앙값 조회수·기준 시각(있을 때)
   - **기회 가설 카드**(2026-11-04, 브리프 `opportunities`, #579, `src/components/data/OpportunityCards.tsx`): 2단계 맨 위, 그 아래 회사 관련 인사이트 → 그 밖의 인사이트. 카드마다 하위 주제(씨앗 키워드와 근거) · 가설 한 줄 · 숏츠 적합도 칩(높음 초록 / 불확실 노랑 / 낮음 회색 + 서버 이유) · 연령대 막대("연령대끼리 양 비교 아님") · 잘 되는 형식 · 목표 참고값 · 연결 상품 · 한계 · 접힌 근거(실제 소비·검색 관심: 출처·기간·표본, 키 필요·승인 전은 회색 자리 + 서버 이유) · "기획이 정할 것"(표시만). 근거 출처 이름은 `data_sources`에서 찾아요. 비었으면 서버 `opportunities_reason`
   - 아래 기존 기획안 카드(`promo_concepts`)는 맨 아래 접힌 "참고용 예시 N개" 안으로 옮겼어요
   - **2 인사이트 v2**(2026-11-04, v2 시안 ② 보드 "숏츠를 보게", `src/components/data/ShortsCard.tsx`): 카드마다 판정 칩 하나 · 제목 · 한 문장(서버 `line`) · 숫자 타일 · 연결 상품 · 오른쪽 근거 숏츠 썸네일 최대 3개(서버 `video_links`의 `thumbnail_url`, 없거나 깨지면 회색 자리, 누르면 `video_url` 새 탭, 아래에 서버 `ad_usable`·`caution_types` 칩. `VideoLink`에 제목이 없어 alt는 "근거 숏츠 N") · 접힘 하나 "근거 전체 보기"(근거·한계·예시 아이디어·광고 재료 판정·연령대 막대·숏츠 형식·번호 복사). 판정 칩·타일은 두 카드 같은 규칙(`verdictOf`·`shortsTiles`, 서버 칸 그대로, 화면에서 고르지 않음): 판정 칩 = `shorts_fit.level` high "숏츠로 해볼 만함", 나머지·표본 부족(`shorts_fit_status` unknown) "아직 불확실"(마우스를 올리면 서버 이유), 칸 없는 예전 응답은 칩 없음 · 타일 숏츠 반응(`shorts_fit.ratio`·`samples`) / 가장 오른 연령(`top_age_band`·`top_age_band_ratio`) / 목표 참고값(`target_views_reference`), 값이 없으면 그 타일 없음. 근거 숏츠: 기회 가설 = 카드 `video_links` → 브리프 `facts` 중 그 카드(`about`·`fact_ids`)의 YouTube 주소, 인사이트 = `evidence.video_links` → `evidence.links` + `facts`. 순서: 회사 관련·기회(기회 가설 → 회사 관련 인사이트) → 상품이 연결된 그 밖의 인사이트 → 접힌 "상품 연결 없는 화제 N개" → 접힌 브리프 한계·불러온 곳 → 접힌 참고용 예시(기획안 카드)
   - **근거 요약**(2026-11-05, #710 `evidence_highlights`, `Highlights`): 한 문장 아래 근거마다 출처 배지(네이버 검색·네이버 쇼핑·YouTube·Google) · 배수 크게(`ratio`, 평소 값이 없으면 지금 값 `value`+`unit`) · "평소 vs 지금" 가로 막대 2개(회색 `baseline_value`, 파랑 `value`, 길이는 둘 중 큰 값에 대한 비율) · 서버 문장(`sentence`) 한 줄. 평소 값이 없는 근거는 막대 없이 숫자와 문장만. 근거 숏츠는 서버 `evidence_shorts`(제목·조회수·광고 칩)를 먼저, 이어서 예전 칸(`video_links`·근거 주소)으로 최대 3개. 접힘 안 "근거 숫자 N개" = 그 카드 `facts` 중 근거 요약(`fact_id`)에 없는 나머지 전부. 연령대 막대는 서버 `top_age_band`(가장 오른 연령대)를 굵은 파랑 글자·옅은 바탕으로 강조
   - **참고용 예시(기획안 카드)**(2026-11-03, `promo_concepts` 계약 #415·#444, `src/components/data/PromoConcepts.tsx`): 맨 위 "캣북스 숏츠 광고 기획안 초안" · "다시 만들기"(계약 `regenerate`) · 재료 한 줄(상품·트렌드·시즌·형식 개수, 못 읽은 출처는 서버 이유) · 접힌 "뺀 재료 N개 보기"(뺀 지금 인기 주제·시즌 확인 키워드·버린 초안과 서버 이유)
   - 왼쪽 "잘 되는 숏츠 형식" 막대: 기획안 재료 `shorts_formats`(서버 대표값)라 카드 칩의 평균 조회수와 같아요. 아래 표본 한계는 `shorts_stats`의 `limitation` 서버 문장(2단계를 열 때 한 번). 형식별·카테고리별 숏츠 표는 뺐어요
   - 오른쪽 카드 순서: 칩(길이·형식·트렌드 출처: 지금 인기 파랑, 시즌 보라, 회사 이벤트 초록, 트렌드 없음 회색) → 제목 → "왜 맞나"(`fit_reason`) → 콘티(넓은 화면 가로, 좁은 화면 세로, 서버 문장 앞의 "1컷:" 번호는 떼고 한 번만) → 등장 상품·가격 → 주의(노랑, 코드 경고 + 주의사항) → "기획팀에 보내기" 꺼 둠("보내기는 승인 절차 등록 후 열려요"). 👍/👎는 뺐어요. 
   - 2 인사이트 하위 탭에서 "영상 소재 추천"(`content_recommend` 카드)은 뺐어요(2026-11-03). 서버 skill은 그대로 있고 화면만 부르지 않아요. 루프 2단계 칩은 인사이트 브리프(`trend_insight_brief`) 응답으로 정해요
   - 4 성과 하위 탭(`/data/trend#result`)의 **캠페인 효과**(`campaign_effect`, `src/components/data/CampaignEffect.tsx`, 다른 하위 탭에 다녀와도 결과가 남아요): campaign_id(선택)·시작·끝 시각으로 주문 방향·증분·기준선, 쿠폰 누적 사용률(서버 고정 문장 그대로), 매출·7일 넘는 캠페인은 서버의 "확인할 수 없음 + 이유"를 그대로 보여요(7일 이하 여러 날 캠페인은 #310부터 판정). 처음 열 때는 부르지 않고, 기간을 넣고 "측정"을 눌러야 불러요(그 전엔 안내 문구만, 루프 4단계 칩은 "측정 대기"). 기준선 정의(`baseline_rule`)와 기준선에서 뺀 구간(`baseline_note`)은 기준선 줄 아래에 서버 문장 그대로 보여요. 루프 1·2·4단계 칩은 이 탭의 trend_scan·promo_concepts·campaign_effect 응답이 정상이면 "동작 중", 실패면 "연결 확인 필요"(회색). 테두리도 같이 바뀌어요: 동작 중 파란 실선, 확인 중 회색 실선, 연결 확인 필요는 준비 중 단계와 같은 점선 회색(범례도 같은 표에서 그림)
   - LLM 설정이 없으면 설명 문장은 규칙 기반 문장("○○ 검색이 직전 56일 평소의 N배입니다")으로 나와요. 데이터 AI가 꺼지면 숫자 없이 이유만 보여요

화면이 부르는 주소:

| 화면 부분 | 화면이 부르는 주소 | 실제 서버 |
| --- | --- | --- |
| 총괄 켜짐/꺼짐 칩 | `GET /orch/health` | 총괄 orchestrator 8000 `/health` |
| 장애 사건 목록 | `GET /orch/api/incidents` | 총괄 8000 `/api/incidents` |
| 고른 사건 상세 | `GET /orch/api/incidents/{context_id}` | 총괄 8000 `/api/incidents/{context_id}` |
| 부서별 호출 현황(총괄 AI가 부서를 부른 실측) | `GET /orch/api/departments` | 총괄 8000 `/api/departments` (11/23부터 캣북스를 거치지 않고 직접 읽어요) |
| 데이터 AI 켜짐/꺼짐 칩 | `GET /data-a2a/health` | 데이터 AI data 8106 `/health` |
| 운영 지표 (`/data/ops`) | `POST /data-a2a/a2a` (skill `kpi_summary`, 토큰 `VITE_DATA_A2A_TOKEN`) | 데이터 AI 8106 `/a2a` |
| 트렌드&콘텐츠 (`/data/trend`) | `POST /data-a2a/a2a` (skill `trend_scan`, 입력 비우면 회사 기본 키워드) | 데이터 AI 8106 `/a2a` → 네이버 검색어 트렌드 |

`/orch`, `/data-a2a`는 개발 서버 프록시예요 (`vite.config.ts`, `ORCHESTRATOR_PROXY_TARGET`·`DATA_PROXY_TARGET`).

## 서비스 실서버 연결 체크리스트

서비스 화면을 실제 백엔드에 붙일 때 이 순서로 확인해요. 데이터 분석(`/data`)을 예로 들어요.

1. **화면이 부르는 주소 표**: 화면 코드(`src/pages/<화면>.tsx`, `src/lib/<서비스>.ts`, `src/components/<서비스>/`)에서 `fetch`하는 주소를 전부 찾아 표로 적고, 실제 모드에서 각 주소가 응답하는지 확인해요
   - 예: 위 "화면이 부르는 주소" 표 (총괄 3개, 데이터 AI 2개)
2. **진짜 모드에서 데이터가 생기는 방법**: 화면에 값이 채워지려면 백엔드에서 무슨 일이 있어야 하는지 찾아 적어요. 시드나 녹화본이 아니라 실제 흐름으로 만들어요
   - 예: 결제 장애 주입(`backend/scripts/shop_fault.sh failure`) → 쇼핑몰 감시 `shop.degraded` → 총괄 사건 → 데이터 AI 단계
3. **회사 이름·고유 용어 제거**: 특정 회사 이름(예: 캣북스)을 화면에 박지 않아요. 연결된 회사 이름(`src/demo/company.ts`의 `useCompany()`)을 쓰고, 연결 전이면 이름 없이 써요. 문서 번호(SCN-L, 시나리오 A 등)도 화면 문구에서 빼요
   - 예: "데이터분석팀입니다" 앞에 연결된 회사 이름을 붙이고, 없으면 이름 없이
4. **빈 상태·서버 꺼짐 안내**: 값이 없을 때 예시 숫자를 만들지 않고 무엇을 하면 채워지는지 안내해요. "예시 데이터"처럼 녹화본을 전제한 표시는 빼요. 서버가 꺼지면 어느 서버가 꺼졌는지 이름과 포트로 보여 줘요
   - 예: "아직 장애 사건이 없어요…", "데이터 AI 서버(8106)에 연결할 수 없어요", "총괄 서버(8000)에 연결할 수 없어요"
5. **화면 확인 경로**: 실서버로 직접 열어 본 주소를 PR 본문에 적어요
   - 예: http://localhost:3090/data, http://localhost:3090/data/ops, http://localhost:3090/data/trend, 사건 지정은 `/data?incident=<context_id>`

## 받은 요청 확인 방법

받은 요청(`/handoffs`, 코드·API 이름은 할 일함·handoff)은 회사가 켜지 않은 서비스로 가던 일을 AI가 맡은 부서(사람)에게 넘긴 목록이에요. 어느 서비스를 샀든 보이는 기본 메뉴이고, 열린 일이 있으면 메뉴에 개수가 붙어요 (30초마다 다시 셈). 백엔드 흐름은 `backend/README.md` "업무 요청 라우터"에 있어요. 위 체크리스트 순서로 적었어요.

1. **화면이 부르는 주소 표**

   | 화면 부분 | 화면이 부르는 주소 | 실제 서버 |
   | --- | --- | --- |
   | 목록·메뉴 개수 | `GET /api/dashboard/handoffs?status=<open\|done\|rejected>&unit=<부서>` | dashboard-api 8020 |
   | 끝내기·반려 | `POST /api/dashboard/handoffs/{task_id}/complete` `{"result", "status": "done"\|"rejected"}` (사람 토큰 `VITE_SAFETY_HUMAN_TOKEN`) | dashboard-api 8020 |

   코드: `src/pages/Handoffs.tsx`, `src/lib/handoffs.ts`, 업무 이름(skill)을 읽는 말로 바꾸는 표는 `src/lib/labels.ts`의 `SKILL_KO`
2. **진짜 모드에서 데이터가 생기는 방법**: 서비스 일부만 켜고, 꺼진 서비스로 가는 요청을 만들어요
   - `backend/config/org.example.yaml`을 `config/org.yaml`로 복사해 부서 이름을 고쳐요 (조직도에 없는 업무는 할 일함에 안 들어가고 `no_assignee`로 실패해요)
   - `backend/.env`에 `AX_ENABLED_SERVICES=<켤 서비스 id, 쉼표>`를 적고 `bash scripts/run_all.sh`로 켜요. 예: 재무(`finance`)를 빼고 켜면 다른 AI가 재무에 맡기는 일(정산 보류 등)이 재무 담당 부서 할 일함에 쌓여요
   - 그다음 "데이터 분석 화면 확인 방법" 3번처럼 결제 장애를 주입하면, 사건 처리 중 꺼 둔 서비스로 가는 일이 할 일함에 들어와요
3. **회사 이름·고유 용어 제거**: 부서·담당자 이름은 조직도(`org.yaml`)에서 온 API 값을 그대로 보여 줘요. 화면 코드에 회사·부서 이름이 없어요. 서비스 이름은 `src/demo/services.ts`의 이름을 써요
4. **빈 상태·서버 꺼짐 안내**
   - 열린 일이 없으면: "넘겨받은 일이 없어요. 회사가 켜지 않은 서비스로 가는 일이 여기 쌓여요."
   - 서버가 꺼지면: "dashboard-api(8020)에 연결할 수 없어요" (메뉴 개수는 숨겨요)
   - 사람 토큰이 비어 있으면 끝내기·반려 버튼을 끄고 이유를 보여 줘요. 외부에서 들어온 내용(`untrusted`)은 글자 그대로만 보여 주고 HTML로 해석하지 않아요
   - 이벤트 버스가 없어 `handoff.completed`를 못 보내면 서버가 503으로 일을 열어 둬요. 화면은 서버 메시지를 그대로 보여 줘요
5. **화면 확인 경로**: http://localhost:3090/handoffs (열린 일), `/handoffs?status=done`, `/handoffs?status=`(전체), `/handoffs?unit=<부서>`, 한 건 지정은 `/handoffs?id=<task_id>`

## 장애 대응 (DejaFix)

DejaFix 화면은 띄우지 않아요. DejaFix API 계약(`DejaFix/DejaFix` `contracts/api.md` #10)의 `GET /api/incidents?status=problem`으로 **지금 진행 중인 장애만** 받아서 AXcellent가 그려요 (`src/pages/Incidents.tsx`, `src/lib/dejafix.ts`).

- 항상 **실제 DejaFix 데이터**를 불러요. DejaFix 주소·계정은 화면의 **회원·서버 관리 › DejaFix 연결**에서 정해요(도구 연결 보관함).
  개발 서버(`dejafix-proxy.ts`)는 `/dejafix-api`를 백엔드 dejafix-proxy(`http://127.0.0.1:8030`, `run_all.sh`가 띄움)로 그대로 넘기고,
  그 프록시가 보관함의 계정으로 대신 로그인해요. 그래서 DejaFix 토큰과 비밀번호는 화면 코드에 실리지 않아요. 읽기(GET)만 넘겨요.
- dejafix-proxy는 부르는 쪽 토큰을 확인해요(`/healthz`만 토큰 없이). 화면은 다른 백엔드 호출처럼 사람 토큰(로그인 세션 토큰, 없으면 공용
  `VITE_SAFETY_HUMAN_TOKEN`)을 `Authorization: Bearer`로 붙여요. 관리자·일반회원 세션 모두 통과해요. 토큰이 없거나 끊겼으면 "다시 로그인" 안내를 띄워요.
- 보관함을 거치지 않고 DejaFix 백엔드에 바로 붙일 때만 `frontend/.env`에 `DEJAFIX_PROXY_TARGET`(예: `http://127.0.0.1:18000`)과
  `DEJAFIX_USERNAME`·`DEJAFIX_PASSWORD`(viewer 이상)를 넣어요. 그러면 개발 서버가 대신 로그인해요.
- 30초마다 다시 받아요. 응답의 `meta.stale`이 true면 "수집 멈춤" 안내를 띄워요.
- 예전에 `public/dejafix/`에 넣어 두던 DejaFix 빌드본과 `scripts/build-dejafix.mjs`는 지웠어요.
