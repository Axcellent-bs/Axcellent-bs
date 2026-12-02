// node --test로 돈다 (npm test). 대화방 의뢰 진행 카드: 번호 찾기(총괄 문장만) · 단계 칩·버튼 · 같은 의뢰 알림 줄 숨김 · 보고서·제안 잇기 · 토큰 없으면 카드 없음.
import assert from "node:assert/strict";
import { test } from "node:test";
import { attachRequestCards, closingOfRequest, directItemId, infraOfRequest, madeVideo, noticeIdOf, perfStep, placeRequestCards, planCard, planLookupDue, proposalOfRequest, requestActionError, reportIdOfRequest, requestIdOf, resultStep, showRequestCard, stepRows, composeRedoNote, isRedoing, previousProposals, previousRefsOf, redoCountLine, redoCountOf, redoError, redoLimited, requestIdOfContext, trendRedo } from "./requestCards.ts";
import { progressKeepPolling } from "./chatCards.ts";
import type { StepStatus, WorkRequestRow } from "./workRequests.ts";

const RID = "wr_732efb95e9";

test("requestIdOf: 총괄 코드 문장 '(번호 wr_…)' · '[의뢰 wr_…]'만", () => {
  assert.equal(requestIdOf(`의뢰를 접수했어요. (번호 ${RID}) '홍보 영상 만들기'로 분류했어요`), RID);
  assert.equal(requestIdOf(`[의뢰 ${RID}] 데이터분석이 분석을 진행 중이에요`), RID);
  assert.equal(requestIdOf(`${RID} 어떻게 됐어요?`), null); // 형식 밖 (고객이 번호만 적은 글)
  assert.equal(requestIdOf("(번호 wr_732efb95e) 짧음"), null);
  assert.equal(requestIdOf("(번호 wr_732EFB95E9) 대문자"), null);
  assert.equal(requestIdOf("[의뢰 wr_732efb95e9x]"), null);
  assert.equal(requestIdOf(null), null);
  assert.equal(noticeIdOf(`[의뢰 ${RID}] 진행 중`), RID);
  assert.equal(noticeIdOf(`의뢰를 접수했어요 (번호 ${RID})`), null);
});

test("카드는 번호가 처음 나온 총괄 줄 아래 하나, 같은 의뢰의 다음 알림 줄은 그 방에서 숨김, 사람 말에서는 찾지 않음", () => {
  const { cardAt, hidden } = placeRequestCards([
    { id: "u1", room: "all", text: `[의뢰 ${RID}] 사람이 따라 적은 글`, fromOrchestrator: false },
    { id: "o1", room: "all", text: `의뢰를 접수했어요. (번호 ${RID})`, fromOrchestrator: true },
    { id: "o2", room: "all", text: `[의뢰 ${RID}] 데이터분석이 분석을 진행 중이에요`, fromOrchestrator: true },
    { id: "o3", room: "all", text: "다른 답", fromOrchestrator: true },
    { id: "o4", room: "all", text: `[의뢰 ${RID}] 기획이 받았어요`, fromOrchestrator: true },
    { id: "x1", room: "ctx_inc_1", text: `[의뢰 ${RID}] 다른 방에서 처음`, fromOrchestrator: true },
    { id: "o5", room: "all", text: "[의뢰 wr_0000000001] 다른 의뢰", fromOrchestrator: true },
  ]);
  assert.deepEqual([...cardAt], [["o1", RID], ["x1", RID], ["o5", "wr_0000000001"]]);
  assert.deepEqual([...hidden].sort(), ["o2", "o4"]);
});

// 11/24 ① 같은 전체 대화방에 홍보 영상 의뢰 4개: 대화마다 메시지 id가 m1·m2…로 다시 시작해 접수 말풍선 id가 모두 같았고,
// id 키(cardAt)로 붙이던 카드가 마지막 의뢰 번호(wr_7bc5…)로 덮였다
const FOUR = ["wr_aa06000001", "wr_cb45000002", "wr_e783000003", "wr_7bc5000004"];
type Item = { id: string; room: string; text: string; orch: boolean; requestCard?: string };
const attach = (items: Item[]) => attachRequestCards(items,
  (it) => ({ id: it.id, room: it.room, text: it.text, fromOrchestrator: it.orch }),
  (it, requestCard) => ({ ...it, requestCard }));

test("같은 방 의뢰 4개 → 카드 4개가 각자 번호 (대화 id를 넣은 말풍선 id)", () => {
  const items: Item[] = FOUR.flatMap((rid, i) => [
    { id: directItemId("orchestrator", `t${i}`, "m1"), room: "all", text: "홍보 영상 만들어 줘", orch: false },
    { id: directItemId("orchestrator", `t${i}`, "m2"), room: "all", text: `의뢰를 접수했어요 (번호 ${rid})`, orch: true },
  ]);
  assert.equal(new Set(items.map((it) => it.id)).size, items.length); // 대화가 달라 id가 겹치지 않는다
  const out = attach(items);
  assert.deepEqual(out.filter((it) => it.requestCard).map((it) => it.requestCard), FOUR);
  for (const it of out) if (it.requestCard) assert.ok(it.text.includes(it.requestCard), it.id);
});

test("말풍선 id가 같아도(예전 direct:orchestrator:m2) 카드 번호가 섞이지 않고, 알림 줄 숨김도 제 줄만", () => {
  const same = "direct:orchestrator:m2";
  const items: Item[] = [
    ...FOUR.map((rid) => ({ id: same, room: "all", text: `의뢰를 접수했어요 (번호 ${rid})`, orch: true })),
    { id: same, room: "all", text: `[의뢰 ${FOUR[0]}] 기획이 받았어요`, orch: true },
  ];
  const out = attach(items);
  assert.deepEqual(out.map((it) => it.requestCard), FOUR); // 알림 줄은 빠지고 접수 4줄이 각자 번호
  const { cards, skip } = placeRequestCards(items.map((it) => ({ id: it.id, room: it.room, text: it.text, fromOrchestrator: it.orch })));
  assert.deepEqual(cards, [...FOUR, null]);
  assert.deepEqual(skip, [false, false, false, false, true]);
});

test("1:1(DirectChat)도 줄 위치로: 한 대화에 의뢰 2개면 각자 번호, 같은 번호 카드는 하나", () => {
  const msgs = [
    { id: "m2", room: "direct", text: `의뢰를 접수했어요 (번호 ${FOUR[0]})`, fromOrchestrator: true },
    { id: "m4", room: "direct", text: `의뢰를 접수했어요 (번호 ${FOUR[3]})`, fromOrchestrator: true },
    { id: "m5", room: "direct", text: `[의뢰 ${FOUR[0]}] 영상 제작안이 나왔어요`, fromOrchestrator: true },
    { id: "m6", room: "direct", text: `[의뢰 ${FOUR[3]}] 영상 제작안이 나왔어요`, fromOrchestrator: true },
  ];
  const { cards, skip } = placeRequestCards(msgs);
  assert.deepEqual(cards, [FOUR[0], FOUR[3], null, null]);
  assert.deepEqual(skip, [false, false, true, true]);
});

const step = (status: StepStatus, over: Record<string, unknown> = {}) => ({
  status, attempts: 1, grade: null, note: "", reason_code: null as string | null, result_ref: null as string | null, review_id: null,
  handoff_task_id: null, async_task_id: null, started_at: null, finished_at: null, ...over,
});
const row = (steps: Record<string, ReturnType<typeof step>>): Pick<WorkRequestRow, "plan" | "steps"> => ({
  steps,
  plan: [
    { step_id: "s1", dept: "data", skill: "trend_report_create", label: "트렌드 분석 보고서", after: [] },
    { step_id: "s2", dept: "data", skill: "trend_report_insight", label: "기획에 넘길 인사이트", after: ["s1"] },
    { step_id: "s3", dept: "planning", skill: "receive_insight", label: "영상 제작안", after: ["s2"] },
    { step_id: "s4", dept: null, skill: "human_check", label: "사람 확인", after: ["s3"] },
    { step_id: "s5", dept: "marketing", skill: "video_make", label: "영상 제작", after: ["s4"] },
  ],
});

test("단계 → 칩·점·버튼: 사람 확인은 '<다음 단계> 진행' · '여기서 멈추기', 실패·건너뜀은 회색 + note", () => {
  const rows = stepRows(row({
    s1: step("completed", { result_ref: "tr_86f1aa" }), s2: step("completed"), s3: step("completed", { result_ref: "PROP-12" }),
    s4: step("waiting_human", { reason_code: "human_check" }),
  }));
  assert.deepEqual(rows.map((r) => [r.dot, r.chip.label]), [["ok", "완료"], ["ok", "완료"], ["ok", "완료"], ["warn", "사람 확인 대기"], ["gray", "대기"]]);
  assert.deepEqual(rows[3].decide, { approve: "영상 제작 진행", stop: "여기서 멈추기" });
  assert.equal(rows[0].decide, null);
  // 부서 대기(재시작 확인 등)는 사람이 정하는 단계가 아니다
  assert.equal(stepRows(row({ s4: step("waiting_human", { reason_code: "restart_check" }) }))[3].decide, null);
  // 11/24 ③ 재시작으로 멈춘 단계(restart_unconfirmed, wr_a8f5aaa32f): "재시작으로 멈춤" 칩 + 안내 + [다시 보내기][여기서 멈추기]
  const stuck = stepRows(row({
    s1: step("completed", { result_ref: "tr_86f1aa" }), s2: step("completed"),
    s3: step("waiting_human", { reason_code: "restart_unconfirmed", note: "재시작으로 보냄 여부를 알 수 없어 다시 보내지 않았다 (사람이 확인 필요)" }),
  }))[2];
  assert.deepEqual(stuck.chip, { label: "재시작으로 멈춤", tone: "bg-amber-50 text-amber-800" });
  assert.deepEqual(stuck.decide, { approve: "다시 보내기", stop: "여기서 멈추기" });
  assert.equal(stuck.notice, "서버가 다시 켜지면서 이 단계를 보냈는지 몰라 멈췄어요. 같은 일이 두 번 될 수 있으니 담당 부서 화면에서 이미 됐는지 보고 눌러 주세요.");
  assert.equal(stuck.dot, "warn");
  assert.equal(rows[3].notice, undefined); // 사람 확인 단계에는 재시작 안내가 없다
  const failed = stepRows(row({ s1: step("failed", { note: "인스타 한도에 닿아 멈춤" }), s2: step("skipped") }));
  assert.equal(failed[0].muted, "인스타 한도에 닿아 멈춤");
  assert.equal(failed[1].muted, "건너뜀");
  assert.equal(failed[0].dot, "gray");
  assert.equal(stepRows(row({ s1: step("waiting_async") }))[0].dot, "run");
});

test("보고서 id(tr_)와 기획 제안 번호: result_ref가 먼저, 없으면 insightId trend_report:<보고서>", () => {
  const done = row({ s1: step("completed", { result_ref: "tr_86f1aa" }), s3: step("completed", { result_ref: "PROP-12" }) });
  assert.equal(reportIdOfRequest(done), "tr_86f1aa");
  assert.equal(proposalOfRequest(done, []), "PROP-12");
  const noRef = row({ s1: step("completed", { result_ref: "tr_86f1aa" }), s3: step("completed") });
  assert.equal(proposalOfRequest(noRef, [{ id: "PROP-9", insightId: "trend_report:tr_other" }, { id: "PROP-13", insightId: "trend_report:tr_86f1aa" }]), "PROP-13");
  assert.equal(proposalOfRequest(row({ s1: step("completed", { result_ref: "tr_86f1aa" }), s3: step("running") }), [{ id: "PROP-13", insightId: "trend_report:tr_86f1aa" }]), null);
  assert.equal(reportIdOfRequest(row({ s1: step("running", { result_ref: "rep_1" }) })), null); // tr_가 아니면 보고서 칸을 붙이지 않는다
});

test("보고서 진행 폴링은 끝나면 멈추고, 토큰이 없으면 카드가 없다", () => {
  assert.equal(progressKeepPolling("running"), true);
  assert.equal(progressKeepPolling("partial"), false);
  assert.equal(showRequestCard(false, RID), false);
  assert.equal(showRequestCard(true, null), false);
  assert.equal(showRequestCard(true, RID), true);
});

test("기획 단계 칸: 영상 제작안이 있으면 '영상 제작안 · 15초 · 9:16 · 장면 4' + 콘셉트, 기획서가 있으면 칩 '기획서 23'·기획서로 열기", () => {
  const scenes = [0, 2, 6, 11].map((s, i, a) => ({ n: i + 1, startS: s, endS: a[i + 1] ?? 15, visual: "v", caption: "", prompt: "p" }));
  const c = planCard({ id: "PROP-15", spec: "SPEC-23", title: "트렌드 분석: 책", idea: "할 일", videoPlan: { concept: "첫 문장에 빠지는 순간", durationS: 15, aspect: "9:16", scenes } });
  assert.deepEqual(c, {
    chip: "기획서 23", head: "영상 제작안 · 15초 · 9:16 · 장면 4", line: "첫 문장에 빠지는 순간",
    openPath: "/planning/work/specs/SPEC-23", printPath: "/planning/work/specs/SPEC-23?print=1",
  });
});

test("기획 단계 칸: 영상 제작안·기획서가 없으면 '기획 제안' + 할 일 한 줄, 칩 '제안 15'·제안 화면으로", () => {
  assert.deepEqual(planCard({ id: "PROP-15", title: "트렌드 분석: 책", idea: "10대 소설 숏폼 3편" }), {
    chip: "제안 15", head: "기획 제안", line: "10대 소설 숏폼 3편",
    openPath: "/planning/proposals/PROP-15", printPath: "/planning/proposals/PROP-15?print=1",
  });
  assert.equal(planCard({ id: "PROP-15", title: "제목만", idea: "" }).line, "제목만");
});

test("기획 기록 다시 읽기는 1분에 한 번까지", () => {
  assert.equal(planLookupDue(null, 1_000), true);
  assert.equal(planLookupDue(1_000, 1_000 + 59_999), false);
  assert.equal(planLookupDue(1_000, 1_000 + 60_000), true);
});

test("버튼 실패 문구: 403 서버 차단 · 409 이미 처리(목록 다시 읽기) · 404 · 그 밖 상태 코드", () => {
  const err = (status: number) => Object.assign(new Error("x"), { status });
  assert.deepEqual(requestActionError(err(403)), { text: "서버가 막았어요 (403) · 관리자에게 이 경로 허용을 요청해 주세요", reload: false });
  assert.deepEqual(requestActionError(err(409)), { text: "이미 다른 사람이 처리했어요", reload: true });
  assert.deepEqual(requestActionError(err(404)), { text: "의뢰나 단계를 찾지 못했어요", reload: false });
  assert.deepEqual(requestActionError(err(502)), { text: "처리하지 못했어요 (502)", reload: false });
  assert.deepEqual(requestActionError(new TypeError("Failed to fetch")), { text: "처리하지 못했어요", reload: false });
  assert.deepEqual(requestActionError(null), { text: "처리하지 못했어요", reload: false });
});

// ---- 의뢰 영상 성과 · 기획 결과 받기 (11/23)

const PUB = "2026-11-16T03:00:00+00:00";
const cp = (checkpoint: string, over: Record<string, unknown> = {}) => ({ checkpoint, status: "unknown" as const, ...over });
const perf = (over: Record<string, unknown> = {}) => ({
  status: "known" as const, video_id: "TGT1", platform: "instagram", published_at: PUB,
  peer_basis: "@ourshop 최근 릴스 12개 조회 중앙값 (이 영상 빼고, 최대 20개)",
  checkpoints: [
    cp("1h", { status: "known", views: 420, likes: 31, peer_ratio: 0.42 }),
    cp("1d", { status: "known", views: 2100, likes: 140, peer_ratio: 1.6 }),
    cp("3d", { reason: "놓침: 그 시점에 재지 못함 (데이터 끊김)", due_at: "2026-11-19T03:00:00+00:00" }),
    cp("7d", { reason: "측정 중 (100.0시간 뒤 잼)", due_at: "2026-11-23T03:00:00+00:00" }),
  ],
  ...over,
});
const NOW = Date.parse("2026-11-18T04:00:00Z");

test("성과 측정: 영상 제작이 끝난 의뢰만 읽고, 등록 안 됐으면(영상 id 없음) 줄을 더하지 않는다", () => {
  assert.equal(madeVideo({ ...row({ s5: step("completed") }), plan: [{ step_id: "s5", dept: "marketing", skill: "generate_media", label: "영상 제작", after: [] }] }), true);
  assert.equal(madeVideo({ ...row({ s5: step("running") }), plan: [{ step_id: "s5", dept: "marketing", skill: "generate_media", label: "영상 제작", after: [] }] }), false);
  assert.equal(perfStep(null, NOW), null);
  assert.equal(perfStep({ status: "unknown", reason: "캠페인 wr_x에 등록된 영상이 없음", checkpoints: [] }, NOW), null);
});

test("성과 측정 칸: 시점 4칸 (조회·좋아요, 우리 릴스 배수 · 놓침 · 잴 날짜), 출처 한 줄", () => {
  const v = perfStep(perf(), NOW)!;
  assert.deepEqual(v.chip.label, "3일째");
  assert.deepEqual(v.cells.map((c) => [c.name, c.main, c.sub]), [
    ["1시간", "조회 420 · 좋아요 31", "우리 릴스 중앙값의 0.4배"],
    ["1일", "조회 2,100 · 좋아요 140", "우리 릴스 중앙값의 1.6배"],
    ["3일", "놓침", null],
    ["7일", "11/23 잼", null],
  ]);
  assert.equal(v.source, "인스타 @ourshop 릴스 · 공식 API · 매출은 프로모션 링크가 없어 측정 불가");
  assert.equal(v.note, null);
  assert.equal(v.done, false);
});

test("성과 측정 칸: 표본 적음 · 7일 끝 · 게시 계정 없음 같은 서버 이유", () => {
  const low = perfStep(perf({ peer_basis: "표본 적음(low_sample): @ourshop 최근 릴스 2개 (3개 미만이라 배수 없음)",
    checkpoints: [cp("1h", { status: "known", views: 420, likes: 31 })] }), NOW)!;
  assert.equal(low.cells[0].sub, "비교 표본 적음");
  const done = perfStep(perf({ checkpoints: [cp("7d", { status: "known", views: 4500, likes: 300, peer_ratio: 1.5 })] }), NOW)!;
  assert.equal(done.chip.label, "측정 끝");
  assert.equal(done.done, true);
  const missed = perfStep(perf({ checkpoints: [cp("7d", { reason: "놓침: 등록 전에 그 시점이 지남" })] }), NOW)!;
  assert.equal(missed.done, true);
  const why = "회사 설정에 게시 계정 아이디가 없음 ([instagram] publish_username)";
  const none = perfStep(perf({ status: "unknown", reason: why, published_at: null, peer_basis: "우리 게시 계정 최근 릴스 조회 중앙값 (아직 재지 않음)",
    checkpoints: ["1h", "1d", "3d", "7d"].map((k) => cp(k, { reason: why })) }), NOW)!;
  assert.equal(none.chip.label, "확인 필요");
  assert.equal(none.note, why);
  assert.equal(none.source, "인스타 릴스 · 공식 API · 매출은 프로모션 링크가 없어 측정 불가");
  assert.deepEqual(none.cells.map((c) => c.main), ["측정 중", "측정 중", "측정 중", "측정 중"]);
});

test("기획 결과 받기: 이 의뢰로 결과를 받은 제안이면 '제안 N · 늘었음', 아니면 7일 뒤 · 보내는 중", () => {
  const measuring = perfStep(perf(), NOW)!;
  const done = perfStep(perf({ checkpoints: [cp("7d", { status: "known", views: 4500 })] }), NOW)!;
  const got = resultStep(RID, { id: "PROP-15", campaign: RID, result: { direction: "늘었음", summary: "의뢰 영상 7일 조회 4,500회 · 우리 릴스 중앙값의 1.50배" } }, done);
  assert.equal(got.chip.label, "결과 받음");
  assert.equal(got.line, "제안 15 · 늘었음 · 의뢰 영상 7일 조회 4,500회 · 우리 릴스 중앙값의 1.50배");
  // 다른 캠페인의 결과는 이 의뢰 것이 아니다
  assert.equal(resultStep(RID, { id: "PROP-15", campaign: "cmp_1", result: { direction: "줄었음" } }, measuring).chip.label, "7일 뒤");
  assert.equal(resultStep(RID, { id: "PROP-15" }, done).chip.label, "보내는 중");
  assert.equal(resultStep(RID, null, measuring).line, "7일을 재면 기획 제안에 결과를 보내요 · 다음 분석 의뢰의 \"지난번 결과\"에 들어가요");
});

test("기획 칸 열기 주소: 의뢰 번호를 주면 ?request= 로 붙는다 (PDF 주소에는 안 붙음)", () => {
  const c = planCard({ id: "PROP-18", title: "제목", idea: "할 일" }, "wr_d8cf3a9691");
  assert.equal(c.openPath, "/planning/proposals/PROP-18?request=wr_d8cf3a9691");
  assert.equal(c.printPath, "/planning/proposals/PROP-18?print=1");
});


test("재무 손익 정리 단계: 끝났고 번호 모양이 맞을 때만 기간을 돌려준다 (11/26)", () => {
  const plan = [{ step_id: "run", dept: "finance", skill: "closing_report", label: "손익 정리", after: [] as string[] }];
  const row = (status: StepStatus, result_ref: string | null) => ({ plan, steps: { run: { status, result_ref } as never } });
  assert.deepEqual(closingOfRequest(row("completed", "month:2026-11-01")), { period: "month", date: "2026-11-01" });
  assert.deepEqual(closingOfRequest(row("completed", "week:2026-11-23")), { period: "week", date: "2026-11-23" });
  assert.equal(closingOfRequest(row("running", "month:2026-11-01")), null);
  assert.equal(closingOfRequest(row("completed", null)), null);
  assert.equal(closingOfRequest(row("completed", "year:2026-01-01")), null);
  assert.equal(closingOfRequest({ plan: [], steps: {} }), null);
});

test("인프라 의뢰 단계: 끝났고 번호 모양이 맞을 때만 결과를 돌려준다 (11/26)", () => {
  const mk = (skill: string) => [{ step_id: "run", dept: "infra", skill, label: "인프라", after: [] as string[] }];
  const row = (skill: string, status: StepStatus, result_ref: string | null) => ({ plan: mk(skill), steps: { run: { status, result_ref } as never } });
  assert.deepEqual(infraOfRequest(row("current_incidents", "completed", "incidents:2")), { kind: "incidents", count: 2 });
  assert.deepEqual(infraOfRequest(row("current_incidents", "completed", "incidents:0")), { kind: "incidents", count: 0 });
  // 연결 전: 장애 없음으로 읽지 않는다
  assert.deepEqual(infraOfRequest(row("current_incidents", "completed", "incidents:unknown")), { kind: "incidents", count: null });
  assert.deepEqual(infraOfRequest(row("latest_deployments", "completed", "deploys:3")), { kind: "deploys", count: 3 });
  assert.deepEqual(infraOfRequest(row("diagnose_incident", "completed", "suspected")), { kind: "diagnosis", status: "suspected" });
  assert.equal(infraOfRequest(row("current_incidents", "running", "incidents:2")), null);
  assert.equal(infraOfRequest(row("current_incidents", "completed", "incidents:x")), null);
  assert.equal(infraOfRequest(row("diagnose_incident", "completed", "rollback")), null);
  assert.equal(infraOfRequest({ plan: [], steps: {} }), null);
});

test("롤백 상태 단계(11/26, 읽기 전용): 총괄이 센 열린 사건 수 번호만 읽는다", () => {
  const plan = [{ step_id: "run", dept: "orchestrator", skill: "incident_rollback_status", label: "사건 롤백 상태", after: [] as string[], kind: "self" }];
  const row = (status: StepStatus, result_ref: string | null) => ({ plan, steps: { run: { status, result_ref } as never } });
  assert.deepEqual(infraOfRequest(row("completed", "open:0")), { kind: "rollback", open: 0 });
  assert.deepEqual(infraOfRequest(row("completed", "open:2")), { kind: "rollback", open: 2 });
  assert.equal(infraOfRequest(row("running", "open:2")), null);
  assert.equal(infraOfRequest(row("completed", "open:x")), null);
  assert.equal(infraOfRequest(row("completed", "rollback")), null);
  // 다른 부서가 같은 skill 이름을 쓴다고 읽지 않는다
  assert.equal(infraOfRequest({ plan: [{ ...plan[0], dept: "data" }], steps: { run: { status: "completed", result_ref: "open:1" } as never } }), null);
});

// ---- 다시 만들기·다시 짜기 (redo)

test("redo 횟수·다시 짜는 중·이전 제안 목록", () => {
  assert.equal(redoCountOf({ status: "completed" }), 0);
  assert.equal(redoCountLine({ status: "completed" }), null);
  assert.equal(redoCountLine({ status: "completed", redo_count: 2 }), "제작안 다시 짠 횟수 2/3");
  assert.equal(redoLimited({ status: "completed", redo_count: 2 }), false);
  assert.equal(redoLimited({ status: "completed", redo_count: 3 }), true);
  assert.equal(isRedoing({ status: "running", redo_count: 1 }), true);
  assert.equal(isRedoing({ status: "pending", redo_count: 1 }), true);
  assert.equal(isRedoing({ status: "completed", redo_count: 1 }), false);
  assert.equal(isRedoing({ status: "running" }), false);
  assert.deepEqual(previousRefsOf({ status: "completed", previous_refs: ["PROP-1", "", "PROP-2"] }), ["PROP-1", "PROP-2"]);
  assert.deepEqual(previousProposals(["PROP-1"], RID), [{ id: "PROP-1", label: "1번째 제작안", path: `/planning/proposals/PROP-1?request=${RID}` }]);
});

test("composeRedoNote: 칩 문장을 앞에, 글을 뒤에, 비면 null, 500자까지", () => {
  assert.equal(composeRedoNote([], "  "), null);
  assert.equal(composeRedoNote(["톤·분위기", "끝 문구"], ""), "톤·분위기, 끝 문구");
  assert.equal(composeRedoNote(["톤·분위기"], " 더 밝게 "), "톤·분위기. 더 밝게");
  assert.equal(composeRedoNote([], "가".repeat(900))?.length, 500);
});

test("requestIdOfContext: ctx_wr_ 만", () => {
  assert.equal(requestIdOfContext(`ctx_${RID}`), RID);
  assert.equal(requestIdOfContext("ctx_other"), null);
  assert.equal(requestIdOfContext(null), null);
});

test("trendRedo: trend 끝남 + (사람 확인 대기 또는 영상 초안 준비 전)만", () => {
  const plan = [
    { step_id: "trend", dept: "data", skill: "trend_report_create", label: "보고서", grade: null, after: [] },
    { step_id: "plan", dept: "planning", skill: "receive_insight", label: "제작안", grade: null, after: ["trend"] },
    { step_id: "confirm", dept: null, skill: "human_check", label: "사람 확인", grade: null, after: ["plan"] },
    { step_id: "prepare", dept: "marketing", skill: "prepare_video_draft_from_plan", label: "영상 초안 준비", grade: null, after: ["confirm"] },
  ] as unknown as WorkRequestRow["plan"];
  const st = (status: string) => ({ status }) as never;
  const mk = (trend: string, confirm: string, prepare?: string): Pick<WorkRequestRow, "plan" | "steps"> => {
    const steps: WorkRequestRow["steps"] = { trend: st(trend), plan: st("completed"), confirm: st(confirm) };
    if (prepare) steps.prepare = st(prepare);
    return { plan, steps };
  };
  assert.deepEqual(trendRedo(mk("completed", "waiting_human")), { stepId: "trend", ok: true });
  assert.equal(trendRedo(mk("completed", "completed", "running")).ok, false);
  assert.equal(trendRedo(mk("completed", "pending", "pending")).ok, true);
  assert.equal(trendRedo(mk("running", "waiting_human")).ok, false);
});

test("redoError: 결과 코드별 문구, 403은 서버 막음", () => {
  const e = (status: number, code = "", message = "") => Object.assign(new Error(message), { status, code });
  assert.match(redoError(e(409, "busy")).text, /다른 단계가 돌고/);
  assert.match(redoError(e(422, "limit")).text, /3번 다 썼어요/);
  assert.match(redoError(e(422, "not_redoable")).text, /다시 만들 수 없는/);
  assert.match(redoError(e(409, "", "stopped")).text, /멈춘 의뢰/);
  assert.match(redoError(e(404, "missing")).text, /찾지 못했어요/);
  assert.match(redoError(e(403)).text, /403/);
  // 총괄이 실제로 돌려주는 모양: 코드 없이 상태 + 문장 (main.py redo_request_step)
  assert.match(redoError(e(422, "", "이 단계는 다시 만들기를 3번까지 했어요")).text, /3번 다 썼어요/);
  assert.match(redoError(e(422, "", "끝난 보고서·제작안만, 영상 초안 준비 전에만 다시 만들 수 있어요")).text, /다시 만들 수 없는/);
  assert.match(redoError(e(409, "", "삭제한 의뢰는 다시 돌릴 수 없어요. 의뢰문 수정으로 새로 접수해 주세요")).text, /멈춘 의뢰/);
  assert.match(redoError(e(409, "", "지금 진행 중이거나 기다리는 단계가 있어 다시 만들 수 없음")).text, /다른 단계가 돌고/);
});

test("stepRows: redo 칸 (다시 짜는 중)", () => {
  const plan = [{ step_id: "plan", dept: "planning", skill: "receive_insight", label: "제작안", grade: null, after: [] }] as unknown as WorkRequestRow["plan"];
  const r = stepRows({ plan, steps: { plan: { status: "running", redo_count: 1, previous_refs: ["PROP-9"] } as never } });
  assert.deepEqual(r[0].redo, { count: 1, redoing: true, previous: ["PROP-9"] });
});
