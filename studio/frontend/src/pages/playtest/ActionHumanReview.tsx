import { useRef, useState } from "react";
import { backendUrl } from "../../api/client";
import { Button } from "../../components/ui";
import type { AnimationHumanReview } from "../../types";

/** A quarantined preview is visible here without enabling stage playback. */
export function ActionHumanReview({ review, label, busy, onReview }: {
  review: AnimationHumanReview;
  label: string;
  busy: boolean;
  onReview: (animationId: string, approved: boolean) => Promise<void> | void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [opened, setOpened] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const blocked = !review.delivery_approved;
  function close() {
    dialog.current?.close();
    setOpened(false);
  }
  async function decide(approved: boolean) {
    const result = await onReview(review.animation_id, approved);
    // The parent keeps the dialog open on request failure by rejecting.
    void result;
    close();
  }
  return <div className="mt-2 border-t border-line-subtle pt-2">
    <p className="text-[10.5px] text-ink-3" role="status">
      {review.human_approved === true ? "已人工采用" :
        review.human_approved === false ? "已选择不采用" :
          blocked ? "系统已拦截 · 可人工核验" : "可查看并人工核验"}
    </p>
    <button type="button" className="mt-1 min-h-11 rounded-sm px-2 text-[11px] font-medium text-primary hover:bg-primary-tint"
      aria-label={`人工核验${label}`} onClick={() => {
        setLoaded(false); setFailed(false); setOpened(true);
        dialog.current?.showModal();
      }}>人工核验</button>
    <dialog ref={dialog} aria-label={`${label}人工核验`}
      onClose={() => setOpened(false)}
      className="fixed inset-0 m-auto max-h-[92dvh] w-[94vw] max-w-3xl overflow-auto rounded-lg border border-line bg-paper p-4 text-ink backdrop:bg-black/60">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold">{label} · 人工核验</h2>
        <Button onClick={close}>关闭</Button>
      </div>
      <p className="mt-2 text-sm text-ink-2">请完整查看动作，确认人物、朝向和动作效果符合预期后再采用。</p>
      {blocked && <p className="mt-2 rounded-sm bg-warning/10 p-2 text-sm text-ink-2">
        系统未放行：{review.reason || "自动检查未通过"}。你仍可以查看并自行决定是否采用。
      </p>}
      {opened && <div className="mt-3 rounded-md border border-line bg-white">
        {!loaded && !failed && <p className="p-4 text-sm text-ink-3" role="status">正在加载动作预览…</p>}
        {failed && <p className="p-4 text-sm text-danger" role="alert">预览加载失败，请关闭后重新打开。</p>}
        <img src={backendUrl(review.gif_url)} alt={`待人工核验的${label}动画`}
          onLoad={() => setLoaded(true)} onError={() => { setFailed(true); setLoaded(false); }}
          className="h-[50dvh] min-h-48 w-full object-contain" />
      </div>}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="primary" disabled={busy || !loaded || failed}
          onClick={() => { void decide(true).catch(() => undefined); }}>确认采用此动作</Button>
        <Button disabled={busy} onClick={() => { void decide(false).catch(() => undefined); }}>不采用此动作</Button>
      </div>
      <p className="mt-2 text-xs text-ink-3">采用后用于试玩和导出；不采用则保留预览，供再次检查或重新生成。</p>
    </dialog>
  </div>;
}
