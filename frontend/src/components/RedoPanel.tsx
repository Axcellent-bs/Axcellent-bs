import { useId, useState } from "react";
import { useToast } from "@/components/office/useToast";
import { orchestrator } from "@/lib/orchestrator";
import { REDO_TEXT_MAX, composeRedoNote, redoError } from "@/lib/requestCards";
import { refreshWorkRequests } from "@/components/office/useWorkRequests";

// 다시 만들기·다시 짜기 안쪽 상자 (보고서 머리 · 대화방 카드 · 기획서 확인 줄이 같이 쓴다).
// 모양은 InlineConfirm과 같은 회색 상자: 안내 한 줄 + (고르는) 칩 + 글칸 + [확인] [취소]. 문구·칩은 props로 바꾼다.

export interface RedoPanelProps {
  message: string;
  /** 어디가 안 맞았나요? 칸 이름 */
  label?: string;
  chips: readonly string[];
  confirmLabel: string;
  busy?: boolean;
  /** 보낼 글(칩 문장 + 적은 글, 비면 null) */
  onSubmit: (note: string | null) => void;
  onCancel: () => void;
}

export function RedoPanel({ message, label = "어디가 안 맞았나요?", chips, confirmLabel, busy = false, onSubmit, onCancel }: RedoPanelProps) {
  const [picked, setPicked] = useState<string[]>([]);
  const [text, setText] = useState("");
  const id = useId();
  const toggle = (c: string) => setPicked((p) => (p.includes(c) ? p.filter((x) => x !== c) : [...p, c]));
  return (
    <div role="group" aria-label={message} className="mt-1.5 w-full min-w-0 space-y-2 rounded-xl border border-ink-100 bg-ink-50 px-3 py-2.5 text-left text-ink-700">
      <p className="text-[12.5px]">{message}</p>
      <div className="space-y-1.5">
        <label htmlFor={id} className="block text-[12.5px] font-semibold">{label} <span className="font-normal text-ink-500">(선택)</span></label>
        <span className="flex flex-wrap gap-1.5">
          {chips.map((c) => {
            const on = picked.includes(c);
            return (
              <button key={c} type="button" aria-pressed={on} disabled={busy} onClick={() => toggle(c)}
                className={`chip text-xs ${on ? "bg-brand-50 font-bold text-brand-700" : "bg-ink-100 text-ink-700"}`}>{c}</button>
            );
          })}
        </span>
        <textarea id={id} className="field min-h-[64px] w-full text-sm" maxLength={REDO_TEXT_MAX} value={text} disabled={busy}
          onChange={(e) => setText(e.target.value)} placeholder="적지 않아도 돼요" />
        <p className="text-right text-[11.5px] tabular-nums text-ink-500">{text.length}/{REDO_TEXT_MAX}</p>
      </div>
      <span className="flex w-full flex-wrap gap-1.5">
        <button type="button" className="btn-primary px-2.5 py-1 text-xs" disabled={busy} onClick={() => onSubmit(composeRedoNote(picked, text))}>{busy ? "보내는 중…" : confirmLabel}</button>
        <button type="button" className="btn-ghost px-2.5 py-1 text-xs" disabled={busy} onClick={onCancel}>취소</button>
      </span>
    </div>
  );
}

/** 총괄 redo 호출 + 실패 알림. 실패를 삼키지 않고 알림 한 줄로 보인다 (결과 코드별 문구, 403 포함). 알림 노드는 화면 어딘가에 둔다 */
export function useRedoStep(requestId: string | null, stepId: string, onDone?: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const submit = async (note: string | null): Promise<boolean> => {
    if (!requestId) return false;
    setBusy(true);
    try {
      await orchestrator.redoRequestStep(requestId, stepId, note);
      void refreshWorkRequests();
      onDone?.();
      return true;
    } catch (e: unknown) {
      const err = redoError(e);
      toast.show(err.text, { ms: 7000 });
      if (err.reload) void refreshWorkRequests();
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, submit, toast };
}
