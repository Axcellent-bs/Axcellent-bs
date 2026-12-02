// 마케팅 › 제작 기록 삭제(= 숨김, 되돌릴 수 있다) 문구·규칙 (12/02). 순수 계산만 둔다. node --test (recordDelete.test.ts)
// 올린 영상·게시물·파일은 지우지 않는다. 의뢰 삭제(hideRequest)와 같은 뜻이다.

export const BRAND_BLOCK_KO = "대표 캐릭터는 표시를 먼저 떼야 삭제돼요";

/** 삭제 확인 문구 (InlineConfirm danger) */
export const deleteConfirmKo = (title: string): string =>
  `‘${title}’을 삭제할까요? 목록에서 빠지고 [삭제한 기록]에서 되돌릴 수 있어요. 올린 영상·게시물은 지우지 않아요.`;

/** 삭제 메뉴를 보일 수 있는 줄인가: 제작 기록이 있는 줄만 (기록 없는 의뢰 영상 단독 줄은 이번 범위 밖) */
export const canDeleteRow = (w: { recordId: string | null; record: unknown | null }): boolean => w.recordId !== null && w.record !== null;

/** 삭제를 막는 이유 (없으면 null) */
export const deleteBlockReason = (isBrand: boolean): string | null => (isBrand ? BRAND_BLOCK_KO : null);

/** 삭제 실패를 사람이 읽을 문장으로. 403·진행 중 의뢰(RECORD_IN_USE)·대표 캐릭터를 따로 말한다 */
export function deleteErrorKo(status: number, code: string | null, message: string, requestIds: string[]): string {
  if (code === "RECORD_IN_USE") {
    const ids = requestIds.length ? ` (${requestIds.join(", ")})` : "";
    return `진행 중인 의뢰가 쓰고 있어서 삭제할 수 없어요${ids}. 의뢰를 먼저 끝내거나 삭제해 주세요`;
  }
  if (code === "BRAND_CHARACTER") return BRAND_BLOCK_KO;
  if (status === 401 || status === 403) return "삭제할 권한이 없어요. 로그인한 계정을 확인해 주세요";
  return message;
}
