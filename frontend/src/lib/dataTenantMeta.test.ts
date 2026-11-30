// node --test로 돈다 (npm test). 11/30 회귀: 캣북스 화면이 data 요청에 회사를 싣지 않아 "장르 없음".
import assert from "node:assert/strict";
import { test } from "node:test";
import { tenantMetaFor } from "./dataTenantMeta.ts";

test("캣북스 세션도 회사를 싣는다(입력 기본값과 같은 별칭 shop-demo)", () => {
  assert.deepEqual(tenantMetaFor("catbooks"), { tenant_id: "shop-demo" });
});

test("다른 회사는 그 회사 id", () => {
  assert.deepEqual(tenantMetaFor("c-cf2f0d"), { tenant_id: "c-cf2f0d" });
});

test("세션이 없으면 싣지 않는다(서버가 회사 없음으로 본다)", () => {
  assert.deepEqual(tenantMetaFor(undefined), {});
});
