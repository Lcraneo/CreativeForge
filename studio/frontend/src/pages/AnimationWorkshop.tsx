import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, PageHeader, SafeImage, Select, Switch, Textarea, cx } from "../components/ui";
import { Icon } from "../components/icons";
import { api, backendUrl } from "../api/client";
import { toast } from "../stores/toastStore";
import { useAssetStore } from "../stores/assetStore";
import type { AnimationResult, CharacterCoverage, CreativeAsset, MotionStyle } from "../types";

const ACTIONS = [["idle", "呼吸待机"], ["walk", "自然行走"], ["run", "轻快奔跑"], ["attack", "单次攻击"], ["jump", "垂直跳跃"]];
const STYLES: Array<[MotionStyle, string, string]> = [
  ["natural", "自然", "均衡幅度，重心转移清晰"],
  ["gentle", "轻柔", "低幅度呼吸与慢速缓动"],
  ["energetic", "活力", "更明确的预备与收势"],
  ["stylized", "风格化", "夸张节奏但保持结构稳定"],
];
const COVERAGES: Array<[CharacterCoverage, string]> = [
  ["auto", "自动判断人物范围"], ["full_body", "完整全身"], ["half_body", "半身像"],
  ["portrait", "头像 / 肖像"], ["partial", "局部身体"],
];

function errorText(cause: unknown) {
  const text = String(cause);
  return text.startsWith("Error:") ? text.slice(7).trim() : text;
}

export default function AnimationWorkshop() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState("");
  const [asset, setAsset] = useState<CreativeAsset | null>(null);
  const [coverage, setCoverage] = useState<CharacterCoverage>("auto");
  const [completion, setCompletion] = useState<"auto" | "preserve" | "complete">("auto");
  const [action, setAction] = useState("idle");
  const [motionStyle, setMotionStyle] = useState<MotionStyle>("natural");
  const [completionInstruction, setCompletionInstruction] = useState("");
  const [skeletal, setSkeletal] = useState(true);
  const [useVideo, setUseVideo] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [result, setResult] = useState<AnimationResult | null>(null);
  const setSelectedAsset = useAssetStore((state) => state.set);
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  function choose(next?: File) {
    if (!next || !next.type.startsWith("image/") || next.size > 12 * 1024 * 1024) return;
    if (preview) URL.revokeObjectURL(preview);
    setFile(next); setPreview(URL.createObjectURL(next)); setAsset(null); setResult(null);
  }

  async function upload() {
    if (!file || uploading) return;
    setUploading(true);
    try {
      const uploaded = await api.uploadCharacter(file);
      setAsset(uploaded); setSelectedAsset(uploaded);
      toast({ tone: "success", title: "人物图片已载入", description: "请选择构图范围与动作参数后生成" });
    } catch (cause) {
      toast({ tone: "danger", title: "图片上传失败", description: errorText(cause).slice(0, 180) });
    } finally { setUploading(false); }
  }

  async function generate() {
    if (!asset || generating) return;
    setGenerating(true); setResult(null);
    try {
      const next = await api.createCharacterAnimation({
        asset_id: asset.id, action, motion_style: motionStyle, coverage, completion,
        completion_instruction: completionInstruction, skeletal: skeletal && !useVideo,
        use_video: useVideo, fps: 12, duration: 1.5, size: 512,
      });
      setResult(next);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["playtest-previews-core", asset.id] }),
        queryClient.invalidateQueries({ queryKey: ["playtest-previews-rest", asset.id] }),
      ]);
      toast({ tone: "success", title: "动作生成完成", description: "结果已返回" });
    } catch (cause) {
      toast({ tone: "danger", title: "动作生成失败", description: errorText(cause).slice(0, 220) });
    } finally { setGenerating(false); }
  }

  const partial = coverage !== "full_body";
  const needsCompletion = partial && completion !== "preserve";

  return (
    <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 md:px-6">
      <PageHeader overline="Character Motion Studio" title="图片动作工坊" description="上传半身、局部或全身人物图片，保持原人物特征并生成结构连贯的动作。" actions={<Badge tone="primary" icon="film">原图驱动</Badge>} />
      <div className="grid grid-cols-12 gap-5">
        <Card className="col-span-12 lg:col-span-5" title="01 · 人物图片" icon="image" right={asset && <Badge tone="success">已载入</Badge>}>
          <input ref={inputRef} type="file" accept="image/png,image/jpeg,image/webp,image/bmp,image/gif" className="hidden" onChange={(event) => choose(event.target.files?.[0])} />
          <button type="button" aria-label="选择人物图片" onClick={() => inputRef.current?.click()} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); choose(event.dataTransfer.files[0]); }} className={cx("relative flex min-h-[360px] w-full items-center justify-center overflow-hidden rounded-md border border-dashed border-line-strong bg-surface-2/40", preview && "border-solid bg-canvas")}>
            {preview ? <img src={preview} alt="待处理的人物图片" className="h-full max-h-[420px] w-full object-contain" /> : <span className="flex flex-col items-center gap-3 text-ink-3"><Icon name="image" className="h-10 w-10 text-primary" /><span className="text-sm font-semibold">拖入人物图片或点击选择</span><span className="text-xs">支持半身像、局部截图与透明 PNG · 最大 12 MB</span></span>}
          </button>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2"><span className="min-w-0 truncate text-xs text-ink-3">{file?.name ?? "尚未选择图片"}</span><Button icon="package" size="sm" loading={uploading} disabled={!file || uploading} onClick={upload}>载入图片</Button></div>
          {asset && <div className="mt-4 grid gap-3 sm:grid-cols-[120px_1fr]"><SafeImage src={backendUrl(asset.image?.url ?? "")} alt={asset.name ?? "上传图片"} className="h-28 w-28 rounded-md border border-line-subtle object-contain" /><div className="text-xs leading-6 text-ink-3"><div>资产 ID：{asset.id}</div><div>尺寸：{asset.image?.size ?? `${asset.source.width}x${asset.source.height}`}</div><div>来源：user-upload</div><Button className="mt-2" size="sm" icon="play" onClick={() => navigate(`/animation-preview?asset=${encodeURIComponent(asset.id)}`)}>打开动画预览</Button></div></div>}
        </Card>
        <Card className="col-span-12 lg:col-span-7" title="02 · 结构与动作" icon="activity" right={<Badge tone={generating ? "primary" : "neutral"}>{generating ? "生成中" : "待机"}</Badge>}>
          <div className="grid gap-4 md:grid-cols-2"><label className="text-xs text-ink-3">人物范围<Select className="mt-1.5" value={coverage} options={COVERAGES.map(([value, label]) => ({ value, label }))} onChange={(event) => setCoverage(event.target.value as CharacterCoverage)} /></label><label className="text-xs text-ink-3">动作<Select className="mt-1.5" value={action} options={ACTIONS.map(([value, label]) => ({ value, label }))} onChange={(event) => setAction(event.target.value)} /></label></div>
          <div className="mt-5 border-t border-line-subtle pt-4"><div className="mb-2 text-xs font-semibold text-ink-2">动作风格</div><div className="grid grid-cols-2 gap-2 md:grid-cols-4">{STYLES.map(([value, label, hint]) => <button key={value} type="button" onClick={() => setMotionStyle(value)} title={hint} className={cx("rounded-sm border px-3 py-2 text-left transition-colors", motionStyle === value ? "border-primary bg-primary-tint text-ink" : "border-line bg-paper text-ink-3 hover:border-line-strong")}><span className="block text-xs font-semibold">{label}</span><span className="mt-1 block text-[10.5px] leading-4">{hint}</span></button>)}</div></div>
          <div className="mt-5 border-t border-line-subtle pt-4"><div className="flex flex-wrap items-center justify-between gap-3"><div><div className="text-xs font-semibold text-ink-2">缺失身体智能补全</div><div className="mt-1 text-[11.5px] text-ink-3">补全只原创缺失部分，生成前后会复查人物数量与全身完整度</div></div><div className="flex items-center gap-2 text-xs text-ink-2"><span>{completion === "preserve" ? "保留原构图" : "允许补全"}</span><Switch checked={completion !== "preserve"} label="允许智能补全" onChange={(checked) => setCompletion(checked ? "auto" : "preserve")} /></div></div>{needsCompletion && <Textarea className="mt-3 min-h-[76px]" rows={2} value={completionInstruction} onChange={(event) => setCompletionInstruction(event.target.value)} placeholder="可选：补充长靴、披风下摆、轻甲护腿等原创设计方向" />}{partial && <div className="mt-3 text-[11.5px] leading-5 text-warning">{completion === "preserve" ? "保留局部构图时只建议生成呼吸待机。" : "半身或局部图片会先进行身体补全。"}</div>}</div>
          <div className="mt-5 grid gap-3 border-t border-line-subtle pt-4 sm:grid-cols-2"><div className="flex items-center justify-between rounded-sm border border-line-subtle bg-surface-1/50 px-3 py-2.5"><span className="text-xs text-ink-2">关节骨骼驱动</span><Switch checked={skeletal} label="关节骨骼驱动" onChange={setSkeletal} /></div><div className="flex items-center justify-between rounded-sm border border-line-subtle bg-surface-1/50 px-3 py-2.5"><span className="text-xs text-ink-2">AI 视频驱动</span><Switch checked={useVideo} label="AI 视频驱动" onChange={setUseVideo} /></div></div>
          <Button className="mt-5 w-full" variant="primary" size="lg" icon="spark" loading={generating} disabled={!asset || generating} onClick={generate}>{generating ? "正在生成动作…" : "生成自然动作"}</Button>
        </Card>
      </div>
      {result && <Card title="03 · 动作结果" icon="play"><div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_280px]"><div className="grid min-h-[300px] place-items-center overflow-hidden rounded-md border border-line-subtle bg-surface-2/40 p-4">{result.urls.video ? <video src={backendUrl(result.urls.video)} controls loop muted playsInline className="max-h-[480px] max-w-full" /> : <img src={backendUrl(result.urls.gif)} alt="生成的循环动作" className="max-h-[480px] max-w-full" />}</div><div className="space-y-3"><Badge tone="success">{result.frame_count} 帧 · {result.fps} FPS</Badge></div></div></Card>}
    </div>
  );
}
