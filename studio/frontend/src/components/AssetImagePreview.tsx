import { useLayoutEffect, useRef, useState } from "react";
import { Button, SafeImage } from "./ui";

/** 原画局部检查独立于页面缩放；原生 dialog 提供焦点管理及返回/关闭语义。 */
export function AssetImagePreview({ src, alt }: { src: string; alt: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(100);
  useLayoutEffect(() => {
    const area = viewport.current;
    if (!area) return;
    // 放大后仍对准画面中心，避免先看到留白、角色被推到屏幕外。
    area.scrollLeft = (area.scrollWidth - area.clientWidth) / 2;
    area.scrollTop = (area.scrollHeight - area.clientHeight) / 2;
  }, [zoom]);
  function reset() {
    setZoom(100);
    viewport.current?.scrollTo?.(0, 0);
  }
  return (
    <>
      <button
        type="button"
        className="h-full w-full cursor-zoom-in"
        aria-label={`放大查看${alt}`}
        onClick={() => {
          reset();
          dialog.current?.showModal();
        }}
      >
        <SafeImage src={src} alt={alt} className="h-full w-full object-contain" />
      </button>
      <dialog
        ref={dialog}
        aria-label="原画细节查看"
        className="fixed inset-0 m-auto h-[90dvh] w-[94vw] max-w-none rounded-lg border border-line bg-paper p-0 text-ink backdrop:bg-black/60"
      >
        <div className="flex h-full flex-col">
          <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line p-3">
            <span className="mr-auto truncate">{alt}</span>
            <Button
              aria-label="缩小原画"
              disabled={zoom <= 100}
              onClick={() => setZoom((z) => z - 50)}
            >
              −
            </Button>
            <output aria-live="polite">{zoom}%</output>
            <Button
              aria-label="放大原画"
              disabled={zoom >= 300}
              onClick={() => setZoom((z) => z + 50)}
            >
              ＋
            </Button>
            <Button onClick={reset}>复位</Button>
            <Button onClick={() => dialog.current?.close()}>关闭</Button>
          </div>
          <div
            ref={viewport}
            className="min-h-0 flex-1 overflow-auto overscroll-contain bg-surface-1"
          >
            <img
              src={src}
              alt={`${alt}细节`}
              draggable={false}
              className="block max-w-none select-none object-contain"
              style={{ width: `${zoom}%`, height: `${zoom}%` }}
            />
          </div>
        </div>
      </dialog>
    </>
  );
}
