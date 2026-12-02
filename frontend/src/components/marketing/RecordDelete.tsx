import { useEffect, useState } from "react";
import { Link } from "react-router";
import { InlineConfirm, InlineNote } from "@/components/InlineConfirm";
import { listBrandCharacters, markBrandCharacter } from "@/lib/brandCharacters";
import { hideCreativeRecord } from "@/lib/creativeRecords";
import { deleteBlockReason, deleteConfirmKo } from "@/lib/recordDelete";

// 제작 기록 삭제(= 숨김, 되돌릴 수 있다) 조각 (12/02). 의뢰 삭제(RequestActions)와 같은 InlineConfirm 방식.
// 올린 영상·게시물·파일은 지우지 않는다. 실패(403·진행 중 의뢰·대표 캐릭터)는 그 자리 아래에 문장으로 보인다.

const errorText = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

/** 회사 대표 캐릭터 기록 번호 모음. 못 읽으면 오류 문장을 남기고 빈 모음(삭제는 서버가 한 번 더 막는다) */
export function useBrandIds() {
  const [ids, setIds] = useState<ReadonlySet<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const reload = () =>
    listBrandCharacters().then((items) => { setIds(new Set(items.map((c) => c.record_id))); setError(null); },
      (e: unknown) => setError(errorText(e, "대표 캐릭터를 읽지 못했어요")));
  useEffect(() => { void reload(); }, []);
  return { ids, error, reload };
}

/** 목록 줄 끝 ⋯ 메뉴: 열기 · 대표 캐릭터로 · 삭제 */
export function RecordMenu({ recordId, title, href, page, isBrand, onChanged }: {
  recordId: string; title: string; href: string; page: number; isBrand: boolean; onChanged: () => void;
}) {
  const [mode, setMode] = useState<"closed" | "menu" | "delete" | "brand">("closed");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const blocked = deleteBlockReason(isBrand);
  const close = () => { setMode("closed"); };
  const run = (job: () => Promise<unknown>, fallback: string) => {
    setBusy(true);
    setError(null);
    job().then(() => { close(); onChanged(); }, (e: unknown) => setError(errorText(e, fallback))).finally(() => setBusy(false));
  };
  return (
    <div className="flex flex-col items-end px-3 pb-2 sm:px-4">
      <div className="flex items-center gap-1">
        {mode === "menu" && (
          <span className="flex items-center gap-1" role="menu" aria-label="기록 메뉴">
            <Link to={href} state={{ page }} role="menuitem" className="btn-ghost px-2.5 py-1 text-xs">열기</Link>
            {!isBrand && <button type="button" role="menuitem" className="btn-ghost px-2.5 py-1 text-xs" onClick={() => setMode("brand")}>대표 캐릭터로</button>}
            <button type="button" role="menuitem" className="btn-ghost px-2.5 py-1 text-xs text-red-700 disabled:cursor-not-allowed disabled:opacity-50"
              disabled={!!blocked} title={blocked ?? undefined} aria-label={blocked ? `삭제 (${blocked})` : "삭제"} onClick={() => setMode("delete")}>삭제</button>
          </span>
        )}
        <button type="button" className="btn-ghost px-2 py-1 text-xs" aria-haspopup="menu" aria-expanded={mode !== "closed"}
          aria-label={`‘${title}’ 기록 메뉴`} onClick={() => { setError(null); setMode(mode === "closed" ? "menu" : "closed"); }}>⋯</button>
      </div>
      {mode === "delete" && (
        <InlineConfirm danger busy={busy} message={deleteConfirmKo(title)} confirmLabel="삭제"
          onConfirm={() => run(() => hideCreativeRecord(recordId), "기록을 삭제하지 못했어요")} onCancel={close} />
      )}
      {mode === "brand" && (
        <InlineConfirm busy={busy} message={`우리 회사가 쓸 권리가 있는 그림인가요?\n‘${title}’을 회사 대표 캐릭터로 저장해요.`} confirmLabel="대표 캐릭터로 저장"
          onConfirm={() => run(() => markBrandCharacter(recordId), "대표 캐릭터로 저장하지 못했어요")} onCancel={close} />
      )}
      {error && <InlineNote text={error} error />}
    </div>
  );
}

/** 상세 머리 오른쪽 [삭제]. 지우면 `onDeleted`(목록으로) */
export function DeleteRecordButton({ recordId, title, onDeleted }: { recordId: string; title: string; onDeleted: () => void }) {
  const brand = useBrandIds();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const blocked = deleteBlockReason(brand.ids.has(recordId));
  const remove = () => {
    setBusy(true);
    setError(null);
    hideCreativeRecord(recordId).then(onDeleted, (e: unknown) => setError(errorText(e, "기록을 삭제하지 못했어요"))).finally(() => setBusy(false));
  };
  return (
    <div className="w-full min-w-0">
      <button type="button" className="btn-ghost px-2.5 py-1 text-xs text-red-700 disabled:cursor-not-allowed disabled:opacity-50"
        disabled={!!blocked || busy} title={blocked ?? undefined} aria-label={blocked ? `삭제 (${blocked})` : "삭제"} onClick={() => setConfirming(true)}>삭제</button>
      {confirming && <InlineConfirm danger busy={busy} message={deleteConfirmKo(title)} confirmLabel="삭제" onConfirm={remove} onCancel={() => setConfirming(false)} />}
      {brand.error && <InlineNote text={brand.error} error />}
      {error && <InlineNote text={error} error />}
    </div>
  );
}
