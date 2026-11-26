import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AssetLoadState } from "../components/AssetLoadState";
import { Badge, Button, Card, Input, PageHeader, SafeImage, cx } from "../components/ui";
import { Icon } from "../components/icons";
import { useAssetLoader } from "../stores/assetStore";
import type { CreativeAsset } from "../types";

/** 独立动画工作台：先提供可验收的时间轴/帧选择/播放控制，生成仍复用现有资产链路。 */
export default function AnimationStudio() {
  const asset = useAssetLoader();
  if (!asset) return <AssetLoadState />;
  return <AnimationEditor key={asset.id} asset={asset} />;
}

function AnimationEditor({ asset }: { asset: CreativeAsset }) {
  const navigate = useNavigate();
  const frames = asset.animation?.frames ?? [];
  const [selected, setSelected] = useState(0);
  const [fps, setFps] = useState(asset.animation?.fps ?? 12);
  const [loop, setLoop] = useState(asset.animation?.loop ?? true);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    if (!playing || frames.length < 2) return;
    const timer = window.setInterval(() => {
      setSelected((current) => {
        const next = current + 1;
        if (next < frames.length) return next;
        return loop ? 0 : current;
      });
    }, 1000 / Math.max(1, fps));
    return () => window.clearInterval(timer);
  }, [fps, frames.length, loop, playing]);

  const current = frames[selected];
  const preview = current?.image || asset.image?.url || asset.source?.ai_image?.url;
  const timelineWidth = useMemo(() => Math.max(640, frames.length * 96), [frames.length]);

  return (
    <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 md:px-6">
      <PageHeader
        overline="Animation Atelier"
        title="独立动画工作台"
        description="选择动作帧、调整播放参数并在时间轴上检查角色动画；生成按钮仍会回到当前资产的真实动画链路。"
        actions={
          <>
            <Badge tone="primary" icon="film">{asset.name ?? asset.id}</Badge>
            <Button variant="secondary" icon="cube" onClick={() => navigate(`/asset?asset=${encodeURIComponent(asset.id)}`)}>
              查看资产
            </Button>
          </>
        }
      />

      <div className="grid grid-cols-12 items-start gap-5">
        <Card title="预览 Preview" icon="play" className="col-span-12 lg:col-span-7" bodyClassName="p-4">
          <div className="relative grid aspect-video min-h-[280px] place-items-center overflow-hidden rounded-lg border border-line-subtle bg-stage-bg">
            {preview ? (
              <SafeImage src={preview} alt={`${asset.name ?? "角色"} 动画帧`} className="h-full w-full object-contain" />
            ) : (
              <div className="text-center text-xs text-stage-text/70">
                <Icon name="image" className="mx-auto mb-2 h-6 w-6" />
                当前资产没有可预览帧
              </div>
            )}
            <div className="absolute bottom-3 left-3 flex items-center gap-2 rounded-md border border-stage-line/40 bg-black/40 px-2 py-1 text-[11px] text-stage-text backdrop-blur-sm">
              帧 {frames.length ? selected + 1 : 0}/{frames.length} · {fps} FPS
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              icon={playing ? "pause" : "play"}
              disabled={frames.length < 2}
              onClick={() => setPlaying((value) => !value)}
            >
              {playing ? "暂停" : "播放"}
            </Button>
            <Button variant="secondary" icon="refresh" onClick={() => setSelected(0)}>
              回到首帧
            </Button>
            <span className="ml-auto text-[11px] text-ink-3">动作 · {asset.animation?.action ?? "—"}</span>
          </div>
        </Card>

        <Card title="播放参数" icon="gauge" className="col-span-12 lg:col-span-5">
          <label className="flex items-center gap-3">
            <span className="w-20 shrink-0 text-[12px] text-ink-3">帧率 FPS</span>
            <Input type="number" min={1} max={60} value={fps} onChange={(event) => setFps(Number(event.target.value) || 1)} />
          </label>
          <label className="mt-3 flex min-h-12 items-center justify-between gap-3 rounded-md border border-line-subtle bg-surface-1 px-3">
            <span className="text-[12px] text-ink-2">循环播放</span>
            <input type="checkbox" checked={loop} onChange={(event) => setLoop(event.target.checked)} className="h-5 w-5 accent-primary" />
          </label>
          <div className="mt-4 border-t border-line-subtle pt-3 text-[11.5px] leading-5 text-ink-3">
            时间轴修改只影响当前工作台预览；导出前请在资产检查页确认最终动作条带和引擎资源。
          </div>
        </Card>
      </div>

      <Card title="时间轴 Timeline" icon="film" right={<Badge tone="neutral">{frames.length} 帧</Badge>}>
        {frames.length === 0 ? (
          <div className="py-10 text-center text-xs text-ink-3">当前资产没有动画帧，请先在试玩舞台生成 AI 动画。</div>
        ) : (
          <div className="cf-scroll overflow-x-auto pb-2">
            <div className="flex gap-2" style={{ minWidth: timelineWidth }}>
              {frames.map((frame, index) => (
                <button
                  key={frame.id ?? index}
                  type="button"
                  aria-label={`选择第 ${index + 1} 帧`}
                  aria-pressed={selected === index}
                  onClick={() => {
                    setSelected(index);
                    setPlaying(false);
                  }}
                  className={cx(
                    "flex min-h-12 w-[84px] shrink-0 flex-col overflow-hidden rounded-md border text-left transition-colors",
                    selected === index ? "border-primary/70 bg-primary-tint" : "border-line-subtle bg-surface-1 hover:border-line-strong",
                  )}
                >
                  <span className="grid h-16 place-items-center bg-stage-bg">
                    {frame.image ? <SafeImage src={frame.image} alt={`第 ${index + 1} 帧`} className="h-full w-full object-contain" /> : <span className="text-[10px] text-stage-text/60">—</span>}
                  </span>
                  <span className="flex items-center justify-between px-2 py-1 text-[10.5px] text-ink-3">
                    <span>F{index + 1}</span>
                    <span>{frame.action ?? asset.animation?.action ?? "—"}</span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
