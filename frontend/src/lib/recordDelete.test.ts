import assert from "node:assert/strict";
import { test } from "node:test";
import { BRAND_BLOCK_KO, canDeleteRow, deleteBlockReason, deleteConfirmKo, deleteErrorKo } from "./recordDelete.ts";

test("삭제 확인 문구는 되돌릴 수 있고 올린 것은 안 지운다고 말한다", () => {
  const text = deleteConfirmKo("단발머리 소녀");
  assert.ok(text.startsWith("‘단발머리 소녀’을 삭제할까요?"));
  assert.ok(text.includes("[삭제한 기록]에서 되돌릴 수 있어요"));
  assert.ok(text.includes("올린 영상·게시물은 지우지 않아요"));
});

test("제작 기록이 없는 의뢰 영상 단독 줄은 삭제 메뉴가 없다", () => {
  assert.equal(canDeleteRow({ recordId: null, record: null }), false);
  assert.equal(canDeleteRow({ recordId: "CR-aaaaaaaaaaaa", record: null }), false);
  assert.equal(canDeleteRow({ recordId: "CR-aaaaaaaaaaaa", record: {} }), true);
});

test("대표 캐릭터는 삭제를 막는다", () => {
  assert.equal(deleteBlockReason(true), BRAND_BLOCK_KO);
  assert.equal(deleteBlockReason(false), null);
});

test("삭제 실패 문구: 진행 중 의뢰 번호·대표 캐릭터·권한 없음", () => {
  assert.match(deleteErrorKo(409, "RECORD_IN_USE", "x", ["wr_1", "wr_2"]), /wr_1, wr_2/);
  assert.equal(deleteErrorKo(409, "BRAND_CHARACTER", "x", []), BRAND_BLOCK_KO);
  assert.match(deleteErrorKo(403, null, "x", []), /권한/);
  assert.equal(deleteErrorKo(500, null, "서버 문장", []), "서버 문장");
});
