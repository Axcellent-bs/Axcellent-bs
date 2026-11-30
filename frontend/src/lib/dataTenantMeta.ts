/** data 요청 meta에 실을 회사(세션 회사 id → meta 칸). 캣북스는 입력 기본값과 같은 별칭 "shop-demo"로 싣는다
 *  (11/24 정식 id로 싣었다가 입력과 어긋나 invalid_input). 11/30부터 meta에 회사가 없으면 서버가 "회사를 모르는
 *  요청"으로 봐서 캣북스 화면이 공통 카탈로그(장르 없음)로 계산됐다 — 캣북스도 꼭 싣는다.
 *  세션이 없으면 싣지 않는다(서버가 회사 없음으로 봐서 아무것도 안 보임). */
export function tenantMetaFor(companyId: string | undefined): { tenant_id?: string } {
  if (!companyId) return {};
  return { tenant_id: companyId === "catbooks" ? "shop-demo" : companyId };
}
