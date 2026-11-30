import { afterEach, describe, expect, it, vi } from "vitest";

// 11/30 회귀: 캣북스 화면이 data 요청 meta에 회사를 싣지 않아 서버가 "회사 없음"으로 계산(장르 없음)
let company: string | undefined;
vi.mock("./humanSession", async (orig) => ({
  ...(await orig<typeof import("./humanSession")>()),
  sessionCompanyId: () => company,
}));

const { dataTenant } = await import("./data");

describe("dataTenant", () => {
  afterEach(() => {
    company = undefined;
  });

  it("캣북스 세션도 회사를 싣는다(입력 기본값과 같은 별칭 shop-demo)", () => {
    company = "catbooks";
    expect(dataTenant()).toEqual({ tenant_id: "shop-demo" });
  });

  it("다른 회사는 그 회사 id", () => {
    company = "c-cf2f0d";
    expect(dataTenant()).toEqual({ tenant_id: "c-cf2f0d" });
  });

  it("세션이 없으면 싣지 않는다(서버가 회사 없음으로 본다)", () => {
    expect(dataTenant()).toEqual({});
  });
});
