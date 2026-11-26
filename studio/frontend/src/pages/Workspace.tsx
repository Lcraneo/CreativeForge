import { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, localCharacterPromptIssue, type LocalCharacterPromptIssue } from "../api/client";
import { useAgentStore } from "../stores/agentStore";
import { useWorkflowStore } from "../stores/workflowStore";
import { useAssetStore } from "../stores/assetStore";
import { toast } from "../stores/toastStore";
import { PromptEnhancementReview, type PromptReview } from "../components/PromptEnhancementReview";
import {
  Badge,
  Button,
  Card,
  Chip,
  Input,
  SectionTitle,
  Select,
  Stamp,
  StatusDot,
  Textarea,
  cx,
} from "../components/ui";
import { Icon } from "../components/icons";
import {
  RococoDivider,
  RococoFrame,
  RococoRibbon,
} from "../components/rococo/RococoOrnaments";
import { EASE_STANDARD, MOTION } from "../lib/motion";
import { NAV_GROUPS } from "../lib/navigation";
import type { GenerationOverrides } from "../types";

/** 四大工区旅程条：章序/名称/副题直接取自导航信息架构，落点 = 各区块首站 */
const JOURNEY = NAV_GROUPS.filter((group) => group.label !== "总览").map((group) => ({
  numeral: group.numeral,
  label: group.label,
  hint: group.hint,
  to: group.items[0].to,
}));

const EXAMPLES = [
  "生成一个像素RPG火焰法师Boss，带攻击动画，并导入Unity",
  "创建一个像素风RPG火焰法师角色，包含待机、攻击动画，并导入Cocos项目",
  "生成一把像素火焰剑道具，导入Unity",
  "做一个像素洞穴Boss，带攻击动画，导入Unity",
];

const ENGINES = [
  { id: "unity", label: "Unity" },
  { id: "cocos", label: "Cocos" },
  { id: "godot", label: "Godot" },
];

const OVERRIDE_OPTIONS: Record<string, Array<[string, string]>> = {
  style: [
    ["auto", "风格：自动"],
    ["pixel", "像素"],
    ["2d", "2D 动漫"],
  ],
  gender: [
    ["auto", "性别：自动"],
    ["female", "女性"],
    ["male", "男性"],
    ["neutral", "中性"],
  ],
  class: [
    ["auto", "职业：自动"],
    ["mage", "法师"],
    ["warrior", "战士"],
    ["archer", "弓箭手"],
    ["rogue", "刺客"],
    ["priest", "牧师"],
    ["summoner", "召唤师"],
    ["druid", "德鲁伊"],
    ["monk", "武僧"],
    ["engineer", "机械师"],
    ["bard", "吟游诗人"],
    ["hero", "冒险者"],
  ],
  element: [
    ["auto", "元素：自动"],
    ["fire", "火焰"],
    ["ice", "冰霜"],
    ["lightning", "雷霆"],
    ["poison", "剧毒"],
    ["nature", "自然"],
    ["water", "潮汐"],
    ["wind", "疾风"],
    ["holy", "神圣"],
    ["dark", "暗影"],
    ["none", "无元素"],
  ],
  hair_color: [
    ["auto", "发色：自动"],
    ["silver", "银白"],
    ["white", "白色"],
    ["gold", "金色"],
    ["black", "黑色"],
    ["red", "赤红"],
    ["blue", "海蓝"],
    ["violet", "紫罗兰"],
    ["green", "墨绿"],
    ["brown", "栗棕"],
    ["pink", "樱粉"],
    ["gray", "灰白"],
  ],
  hair_style: [
    ["auto", "发型：自动"],
    ["long", "长发"],
    ["short", "短发"],
    ["ponytail", "马尾"],
    ["twin_tail", "双马尾"],
    ["braid", "编发"],
    ["curly", "卷发"],
    ["straight", "直发"],
    ["bangs", "齐刘海"],
    ["bald", "光头"],
  ],
  expression: [
    ["auto", "神态：自动"],
    ["cold", "冷笑高傲"],
    ["warm", "温和微笑"],
    ["angry", "愤怒"],
    ["stern", "严肃"],
    ["mysterious", "神秘"],
    ["sad", "忧郁"],
    ["cute", "可爱"],
  ],
  build: [
    ["auto", "体型：自动"],
    ["slim", "修长偏瘦"],
    ["muscular", "健壮魁梧"],
    ["petite", "娇小"],
    ["tall", "高大修长"],
    ["plump", "圆润"],
  ],
  action: [
    ["auto", "动作：自动"],
    ["attack", "攻击"],
    ["walk", "行走"],
    ["idle", "待机"],
  ],
  weapon: [
    ["auto", "武器：自动"],
    ["staff", "法杖"],
    ["sword", "大剑"],
    ["bow", "长弓"],
    ["dagger", "匕首"],
    ["axe", "战斧"],
    ["hammer", "战锤"],
    ["spear", "长枪"],
    ["scythe", "镰刀"],
    ["shield", "盾"],
    ["tome", "魔典"],
    ["orb", "法球"],
    ["none", "无"],
  ],
};

const DEFAULT_STEPS = [
  "Generation 生成",
  "PReCon 像素重建",
  "FAlign 切帧对齐",
  "GImport 引擎导入",
  "QA 质量验证",
];

const WEEKDAYS = "日一二三四五六";

/** 交错进场：整页四个节拍依次浮现；系统声明降级时直通终态 */
const RISE = {
  hidden: { opacity: 0, y: 12 },
  show: { opacity: 1, y: 0, transition: { duration: MOTION.base, ease: EASE_STANDARD } },
};

export default function Workspace() {
  const [goal, setGoal] = useState(EXAMPLES[0]);
  const [engine, setEngine] = useState("unity");
  const [busy, setBusy] = useState(false);
  const [enhancing, setEnhancing] = useState(false);
  const [promptReview, setPromptReview] = useState<PromptReview | null>(null);
  const [enhancementNotice, setEnhancementNotice] = useState("");
  const [acceptedPromptPair, setAcceptedPromptPair] = useState<{ zh: string; en: string } | null>(null);
  const [checkedPrompt, setCheckedPrompt] = useState<{ context: string; issue: LocalCharacterPromptIssue } | null>(null);
  const [promptCandidateEnglish, setPromptCandidateEnglish] = useState("");
  const [promptCandidateChinese, setPromptCandidateChinese] = useState("");
  const currentPromptContextRef = useRef("");
  const [advanced, setAdvanced] = useState(false);
  const [height, setHeight] = useState<string>("");
  const submitBarRef = useRef<HTMLDivElement>(null);
  const [overrides, setOverrides] = useState<Record<string, string>>(() =>
    Object.fromEntries(Object.keys(OVERRIDE_OPTIONS).map((key) => [key, "auto"])),
  );
  const promptContext = JSON.stringify({ goal: goal.trim(), overrides, engine, height, acceptedPromptPair });
  currentPromptContextRef.current = promptContext;
  useEffect(() => { setPromptReview(null); }, [overrides, engine, height]);
  const navigate = useNavigate();
  const location = useLocation();
  const reduceMotion = useReducedMotion();
  const queryClient = useQueryClient();
  const [switchingBackend, setSwitchingBackend] = useState(false);

  const startAgent = useAgentStore((state) => state.start);
  const resetWorkflow = useWorkflowStore((state) => state.reset);
  const plan = useWorkflowStore((state) => state.plan);
  const agentStatuses = useAgentStore((state) => state.agentStatuses);
  const liveTaskId = useAgentStore((state) => state.taskId);
  const agentStatus = useAgentStore((state) => state.status);
  const progress = useAgentStore((state) => state.progress);
  const setAsset = useAssetStore((state) => state.set);

  const modelSettings = useQuery({
    queryKey: ["model-settings"],
    queryFn: api.getModelSettings,
    staleTime: 15000,
  });
  const localAI = useQuery({
    queryKey: ["local-ai-status"],
    queryFn: api.localAIStatus,
    staleTime: 15000,
    retry: false,
  });
  const localMode = localAI.data?.mode === "local" || localAI.data?.mode === "hybrid";

  // 原画后端以后端解析结果为准：徽章展示的就是本次生成真正会走的通道。
  const effectiveBackend = modelSettings.data?.image_backend_effective ?? null;
  const promptIssue = effectiveBackend !== "cloud" && checkedPrompt?.context === promptContext
    ? checkedPrompt.issue
    : null;
  const requestedBackend = modelSettings.data?.image_backend ?? "auto";
  const localImageReady =
    modelSettings.data?.local_image_ready ?? Boolean(localAI.data?.image_generation.ready);
  const cloudImageReady =
    modelSettings.data?.cloud_image_ready ??
    Boolean(
      modelSettings.data?.enabled &&
        modelSettings.data?.base_url &&
        modelSettings.data?.model &&
        modelSettings.data?.has_key,
    );
  const localImageModel =
    modelSettings.data?.local_image_model ?? localAI.data?.image_generation.model ?? "—";
  const localImageEngine = modelSettings.data?.local_image_engine ?? null;
  const cloudImageModel = modelSettings.data?.cloud_image_model ?? modelSettings.data?.model ?? "—";
  // 原画后端状态统一由 /api/settings/model 返回，不再单独读取云扩展能力。

  useEffect(() => {
    const incoming = (location.state as { goal?: string } | null)?.goal;
    if (!incoming) return;
    setGoal(incoming);
    navigate(".", { replace: true, state: null });
    toast({
      tone: "info",
      title: "已载入历史提示词",
      description: incoming.length > 30 ? `${incoming.slice(0, 30)}…` : incoming,
    });
  }, [location.state, navigate]);

  // Android WebView / 输入法会通过 visualViewport 缩短可视区，而不是滚动
  // main。把当前操作带滚入最近可视位置，避免键盘盖住“生成资产”。
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const keepSubmitVisible = () => {
      const target = document.activeElement;
      if (target instanceof HTMLTextAreaElement && target.value === goal) {
        window.requestAnimationFrame(() =>
          submitBarRef.current?.scrollIntoView({ block: "nearest", behavior: "auto" }),
        );
      }
    };
    viewport.addEventListener("resize", keepSubmitVisible);
    viewport.addEventListener("scroll", keepSubmitVisible);
    return () => {
      viewport.removeEventListener("resize", keepSubmitVisible);
      viewport.removeEventListener("scroll", keepSubmitVisible);
    };
  }, [goal]);

  const pipeline = useMemo(() => {
    if (plan && plan.tasks.length > 0) {
      return plan.tasks.map((task) => ({
        label: `${task.capability} ${task.agent}`,
        status:
          agentStatuses[task.id] === "success" || agentStatuses[task.id] === "recovered"
            ? ("done" as const)
            : agentStatuses[task.id] === "running"
              ? ("running" as const)
              : agentStatuses[task.id] === "failed"
                ? ("failed" as const)
                : ("pending" as const),
      }));
    }
    const index = Math.min(4, Math.floor(progress / 20));
    return DEFAULT_STEPS.map((label, position) => ({
      label,
      status: !liveTaskId
        ? ("pending" as const)
        : position < index
          ? ("done" as const)
          : position === index
            ? ("running" as const)
            : ("pending" as const),
    }));
  }, [plan, agentStatuses, progress, liveTaskId]);

  async function generate(compactedPrompt?: string) {
    if (!goal.trim()) {
      toast({
        tone: "warning",
        title: "请输入生成需求",
        description: "请先描述角色、道具或场景，再点击生成资产。",
      });
      return;
    }
    if (busy || agentStatus === "running") return;
    const context = currentPromptContextRef.current;
    setBusy(true);
    setCheckedPrompt(null);
    try {
      const engineLabel = ENGINES.find((item) => item.id === engine)?.label ?? "Unity";
      const text = /unity|cocos|godot/i.test(goal)
        ? goal.trim()
        : `${goal.trim()}，并导入${engineLabel}`;

      const cleaned: GenerationOverrides = {};
      for (const [key, value] of Object.entries(overrides)) {
        if (value && value !== "auto") {
          (cleaned as Record<string, string>)[key] = value;
        }
      }
      if (height.trim()) cleaned.height_cm = Number(height);
      if (compactedPrompt) cleaned._compacted_prompt = compactedPrompt;
      if (acceptedPromptPair?.zh === goal.trim() && acceptedPromptPair.en) {
        (cleaned as Record<string, unknown>)._prompt_zh = acceptedPromptPair.zh;
        (cleaned as Record<string, unknown>)._prompt_en = acceptedPromptPair.en;
        (cleaned as Record<string, unknown>)._prompt_confirmed = true;
      }

      const { task_id } = await api.createTask(text, cleaned);
      resetWorkflow();
      setAsset(null);
      startAgent(task_id, text);
      toast({
        tone: "success",
        title: `任务 ${task_id} 已进入规划`,
        description:
          effectiveBackend === "local"
            ? `将调用本地模型 ${localImageModel} 生成原画`
            : effectiveBackend === "cloud"
              ? `将调用云端 API ${cloudImageModel} 生成原画`
              : "未选择原画后端，Supervisor 将使用离线示意管线",
      });
      navigate("/agents");
    } catch (cause) {
      const issue = localCharacterPromptIssue(cause);
      if (issue) {
        if (context === currentPromptContextRef.current) setCheckedPrompt({ context, issue });
      } else {
        toast({ tone: "danger", title: "任务创建失败", description: String(cause) });
      }
    } finally {
      setBusy(false);
    }
  }

  async function enhancePromptText() {
    const text = goal.trim();
    const requestContext = currentPromptContextRef.current;
    if (!text || enhancing) return;
    setEnhancing(true);
    setPromptReview(null);
    setAcceptedPromptPair(null);
    setCheckedPrompt(null);
    setEnhancementNotice("");
    setPromptCandidateEnglish("");
    setPromptCandidateChinese("");
    try {
      const result = await api.enhancePrompt(text, { ...overrides, engine } as GenerationOverrides);
      if (currentPromptContextRef.current !== requestContext) return;
      if (result?.prompt) {
        const candidate = (result.prompt_zh || result.candidate_prompt || (result.applied !== false ? result.prompt : "")).trim();
        setPromptCandidateEnglish((result.prompt_en || "").trim());
        setPromptCandidateChinese(candidate);
        const reason = result.fallback_reason || "请核对候选，确认采用后才会用于生成";
        setEnhancementNotice(reason);
        if (candidate && (candidate !== text || result.prompt_en)) {
          setPromptReview({ original: text, candidate, reason, english: result.prompt_en });
        }
        toast({ tone: "info", title: candidate && (candidate !== text || result.prompt_en) ? "改写候选待确认" : "提示词未改变", description: reason });
      }
    } catch (cause) {
      toast({ tone: "danger", title: "增强失败", description: String(cause) });
    } finally {
      setEnhancing(false);
    }
  }

  async function chooseImageBackend(backend: "local" | "cloud") {
    if (switchingBackend) return;
    const ready = backend === "local" ? localImageReady : cloudImageReady;
    if (!ready) {
      navigate("/settings");
      toast({
        tone: "warning",
        title: backend === "local" ? "本地原画未就绪" : "云端 API 未配置",
        description:
          backend === "local"
            ? "请安装本地生图模型，或在模型设置中检查本地模型状态"
            : "请在模型设置中填写 Base URL、图像模型与 API Key",
      });
      return;
    }
    setSwitchingBackend(true);
    try {
      const next = await api.saveModelSettings({ image_backend: backend });
      queryClient.setQueryData(["model-settings"], next);
      const label = backend === "local" ? "本地原画" : "云端原画";
      const model = backend === "local" ? next.local_image_model : next.cloud_image_model;
      toast({
        tone: "success",
        title: `已切换到${label}`,
        description: `后续生成将调用 ${model ?? (backend === "local" ? "本地模型" : "云端 API")}`,
      });
    } catch (cause) {
      toast({ tone: "danger", title: "切换失败", description: String(cause).slice(0, 160) });
    } finally {
      setSwitchingBackend(false);
    }
  }

  const now = new Date();
  const greeting =
    now.getHours() < 5 ? "夜深了" : now.getHours() < 11 ? "早上好" : now.getHours() < 14 ? "午安" : now.getHours() < 18 ? "下午好" : "晚上好";
  const dateLabel = `${now.getMonth() + 1}月${now.getDate()}日 周${WEEKDAYS[now.getDay()]}`;
  // 云能力是否可用统一看 cloudImageReady（来自 /api/settings/model）。

  return (
    <motion.div
      className="mx-auto flex w-full max-w-[1440px] flex-col gap-7 px-4 py-6 md:px-7 md:py-8"
      initial={reduceMotion ? false : "hidden"}
      animate="show"
      variants={{ hidden: {}, show: { transition: { staggerChildren: MOTION.fast } } }}
    >
      {/* 案头：目标输入 + 炉温 */}
      <div className="grid grid-cols-12 gap-5">
        <motion.section
          variants={RISE}
          className="cf-sheen cf-vellum relative col-span-12 overflow-hidden rounded-lg border border-line bg-[radial-gradient(720px_300px_at_92%_-28%,rgba(174,191,215,.42),transparent_70%),radial-gradient(520px_260px_at_0%_120%,rgba(255,255,255,.7),transparent_72%)] lg:col-span-7"
        >
          <RococoFrame contentClassName="p-6 xl:p-8">
          {/* 右上角落款：朱印 + 竖排题字，不压正文 */}
          <div
            className="pointer-events-none absolute right-5 top-5 hidden select-none flex-col items-center gap-3 xl:flex"
            aria-hidden="true"
          >
            <Stamp char="造" tone="ember" size={24} />
            <span className="cf-vertical font-serif text-[11px] font-semibold text-ink-3">
              蓝雾工坊
            </span>
          </div>

          <div className="xl:pr-24">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
              <RococoRibbon className="cf-rococo-ribbon--mist">
                Atelier des Assets · N° 01
              </RococoRibbon>
              <span className="cf-ref">{dateLabel}</span>
            </div>
            <h1 className="mt-6 max-w-[15ch] font-serif text-[38px] font-black leading-[1.08] tracking-[-0.03em] [text-wrap:balance] xl:text-[48px]">
              {greeting}，今天锻造什么？
            </h1>
            <p className="mt-3 max-w-[52ch] text-[14px] leading-6 text-ink-3">
              写下目标，Supervisor 自动排开五段炉程，从一句话到可入引擎的资产。
            </p>
            <RococoDivider className="mt-4 h-5 w-44 text-line-strong/85" />
          </div>

          <Textarea
            value={goal}
            onChange={(event) => {
              setGoal(event.target.value);
              setAcceptedPromptPair(null);
              setPromptReview(null);
              setCheckedPrompt(null);
            }}
            onKeyDown={(event) => {
              if ((event.metaKey || event.ctrlKey) && event.key === "Enter") generate();
            }}
            rows={5}
            className="mt-6 min-h-[142px]"
            placeholder="创建一个像素风火焰法师Boss：需要 Idle 动画、Attack 动画、Unity 导出"
          />
          {promptIssue && (
            <div className="mt-3 space-y-2 rounded-sm border border-line p-3 text-xs leading-5 text-ink-2">
              <p role="alert">{promptIssue.message}</p>
              {Boolean(promptIssue.untranslated?.length) && (
                <p>待核对的原文片段：{promptIssue.untranslated?.join("、")}</p>
              )}
              {promptIssue.preview && (
                <>
                  <p lang="en" className="break-words">{promptIssue.preview}</p>
                  <p>精简版省略：<span lang="en">{promptIssue.omitted?.join(" · ")}</span></p>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={busy || agentStatus === "running"}
                    onClick={() => void generate(promptIssue.preview)}
                  >
                    采用精简版并生成
                  </Button>
                </>
              )}
            </div>
          )}
          {promptReview && promptReview.original === goal.trim() ? (
            <PromptEnhancementReview key={promptReview.candidate} review={promptReview}
              onApply={(candidate) => {
                const english = promptCandidateEnglish.trim();
                setAcceptedPromptPair(
                  english && candidate === promptCandidateChinese
                    ? { zh: candidate, en: english }
                    : null,
                );
                setGoal(candidate);
                setPromptReview(null);
                setCheckedPrompt(null);
                setEnhancementNotice("已采用您确认的候选提示词");
                toast({ tone: "success", title: "候选提示词已填入" });
              }}
             onDismiss={() => { setPromptReview(null); setPromptCandidateEnglish(""); setEnhancementNotice("已保留原始需求"); }} />
          ) : enhancementNotice ? <p className="mt-2 text-xs text-ink-3" role="status">{enhancementNotice}</p> : null}

          <div className="mt-5">
            <span className="cf-ref">灵感签 · 点一张即可填入</span>
            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
              {EXAMPLES.map((example, index) => (
                <button
                  key={example}
                  onClick={() => { setGoal(example); setAcceptedPromptPair(null); setCheckedPrompt(null); }}
                  title={example}
                  className="cf-slip flex min-w-0 items-start gap-2.5 rounded-sm border border-line px-3 py-2.5 text-left text-xs leading-[18px] text-ink-3 shadow-e1 transition-[color,border-color,box-shadow,transform] duration-(--motion-fast) ease-standard hover:border-line-strong hover:text-ink active:scale-[0.98]"
                >
                  <span
                    className="cf-display-num shrink-0 pt-0.5 text-[13px] leading-none text-ember-ink-ink"
                    aria-hidden="true"
                  >
                    0{index + 1}
                  </span>
                  <span className="line-clamp-2 min-w-0 [text-wrap:pretty]">{example}</span>
                </button>
              ))}
            </div>
          </div>

            <div
              ref={submitBarRef}
              className="sticky bottom-0 z-10 -mx-1 mt-4 flex scroll-mb-3 flex-wrap items-center justify-between gap-3 bg-paper/95 py-2 backdrop-blur-sm md:static md:mx-0 md:bg-transparent md:py-0 md:backdrop-blur-none"
            >
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void chooseImageBackend("local")}
                disabled={switchingBackend}
                title={
                  localImageReady
                    ? `使用本地模型 ${localImageModel} 生成原画（当前后端：${requestedBackend}）`
                    : "本地原画未就绪，点击前往模型设置"
                }
              >
                <Badge
                  tone={effectiveBackend === "local" ? "primary" : "neutral"}
                  icon="spark"
                  className={cx("cursor-pointer", !localImageReady && "opacity-60")}
                >
                  本地原画 ·{" "}
                  {localImageReady
                    ? `${localImageModel}${localImageEngine === "torch-cuda" ? " · CUDA" : ""}`
                    : "未就绪"}
                </Badge>
              </button>
              <button
                type="button"
                onClick={() => void chooseImageBackend("cloud")}
                disabled={switchingBackend}
                title={
                  cloudImageReady
                    ? `调用云端 API ${cloudImageModel} 生成原画（当前后端：${requestedBackend}）`
                    : "云端 API 未配置完整，点击前往模型设置"
                }
              >
                <Badge
                  tone={effectiveBackend === "cloud" ? "primary" : "neutral"}
                  icon="cube"
                  className={cx("cursor-pointer", !cloudImageReady && "opacity-60")}
                >
                  {cloudImageReady ? `云能力已配置 · ${cloudImageModel}` : "云能力未配置"}
                </Badge>
              </button>
              {ENGINES.map((item) => (
                <Chip
                  key={item.id}
                  icon="cube"
                  active={engine === item.id}
                  onClick={() => { setEngine(item.id); setAcceptedPromptPair(null); }}
                >
                  {item.label}
                </Chip>
              ))}
              <Button
                variant="ghost"
                size="sm"
                icon="layers"
                onClick={() => setAdvanced((value) => !value)}
              >
                {advanced ? "收起参数" : "高级参数"}
              </Button>
              <span className="text-[11.5px] text-ink-3">
                已输入 {goal.length} 字
                <span className="pointer-coarse:hidden"> · ⌘↵ 提交</span>
              </span>
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                size="lg"
                icon="spark"
                loading={enhancing}
                onClick={enhancePromptText}
                disabled={
                  !goal.trim() || enhancing || (localMode
                    ? !localAI.data?.text_enhancement.ready
                    : !modelSettings.data?.enabled || !modelSettings.data?.chat_model)
                }
                title={localMode ? `本地文本模型 ${localAI.data?.text_enhancement.model ?? "未就绪"}` : "用对话模型增强提示词（增强后再生成）"}
              >
                增强提示词
              </Button>
              <Button
                variant="primary"
                size="lg"
                icon="spark"
                loading={busy}
                onClick={() => void generate()}
                disabled={busy || agentStatus === "running"}
              >
                {busy ? "创建中…" : "生成资产"}
              </Button>
              <Button variant="secondary" size="lg" icon="film" onClick={() => navigate("/animation")}>
                图片动作
              </Button>
            </div>
            <p className="basis-full text-xs text-ink-3" role="status">
              {effectiveBackend === "local"
                ? `当前原画：本地模型 ${localImageModel}（本机推理）`
                : effectiveBackend === "cloud"
                  ? `当前原画：云端 API ${cloudImageModel}（抠图与提示词整理仍在本机）`
                  : `原画后端未就绪：${modelSettings.data?.image_backend_reason ?? "请先在模型设置中配置本地模型或云端 API"}`}
              {localMode && localAI.data?.mode === "hybrid"
                ? " 三视图、AI 视频、3D、音频按所选功能调用已配置的 API。"
                : ""}
            </p>
          </div>

          {advanced && (
            <div className="mt-5 border-t border-line pt-4">
              <div className="mb-3 flex items-center gap-2 text-[11px] uppercase tracking-[0.08em] text-ink-4">
                <Icon name="layers" className="h-3.5 w-3.5" />
                生成参数覆盖 · 默认模型与自定义 API 均生效
              </div>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {Object.entries(OVERRIDE_OPTIONS).map(([key, options]) => (
                  <Select
                    key={key}
                    value={overrides[key]}
                    options={options.map(([value, label]) => ({ value, label }))}
                     onChange={(event) => {
                       setOverrides((prev) => ({ ...prev, [key]: event.target.value }));
                       setAcceptedPromptPair(null);
                     }}
                  />
                ))}
                <Input
                  type="number"
                  min={120}
                  max={230}
                  placeholder="身高 cm（自动）"
                  value={height}
                    onChange={(event) => { setHeight(event.target.value); setAcceptedPromptPair(null); }}
                />
              </div>
              <p className="mt-3 text-[11px] text-ink-4">
                留为「自动」的参数由提示词推断；参数会写入 CharacterSpec，用于调色板、原画与三视图。
              </p>
            </div>
          )}
          </RococoFrame>
        </motion.section>

        <motion.div variants={RISE} className="col-span-12 lg:col-span-5">
          <Card
            className="cf-dossier flex h-full flex-col"
            title="生产管线"
            icon="activity"
            bodyClassName="flex flex-1 flex-col p-[18px]"
            right={
              <Badge tone={liveTaskId ? "primary" : "neutral"}>
                <StatusDot tone={liveTaskId ? "running" : "idle"} />
                {liveTaskId ? `${progress}%` : "空闲"}
              </Badge>
            }
          >
            <RococoDivider className="mx-auto mb-3 h-4 w-36 text-line-strong/70" />
            {/* 纵向炉程：一条墨线贯穿五段，节点落在序号上，随任务进度点亮 */}
            <ol className="relative flex flex-1 flex-col justify-between gap-3 py-0.5">
              <span
                className="absolute bottom-3 left-[13px] top-3 w-px bg-line"
                aria-hidden="true"
              />
              {pipeline.map((step, index) => {
                const tone =
                  step.status === "done"
                    ? "border-success bg-success/10 text-success"
                    : step.status === "running"
                      ? "border-primary bg-ember-tint text-primary shadow-[0_0_0_3px_rgba(174,191,215,.32)]"
                      : step.status === "failed"
                        ? "border-danger bg-danger/10 text-danger"
                        : "border-line bg-paper text-ink-4";
                const filled = step.status !== "pending";
                return (
                  <li key={`${step.label}-${index}`} className="relative flex items-center gap-3">
                    <span
                      className={cx(
                        "relative z-10 grid h-[26px] w-[26px] shrink-0 place-items-center rounded-full border-2",
                        tone,
                      )}
                    >
                      {filled ? (
                        <Icon
                          name={
                            step.status === "done"
                              ? "check"
                              : step.status === "running"
                                ? "refresh"
                                : "x"
                          }
                          className="h-3 w-3"
                        />
                      ) : (
                        <span className="cf-display-num text-[10px] leading-none text-ink-4">
                          {index + 1}
                        </span>
                      )}
                    </span>
                    <span
                      className={cx(
                        "min-w-0 truncate text-[12.5px]",
                        step.status === "pending" ? "text-ink-3" : "font-medium text-ink-2",
                        step.status === "running" && "font-semibold text-ink",
                      )}
                    >
                      {step.label}
                    </span>
                    <span className="h-px flex-1 bg-line/70" aria-hidden="true" />
                    <span className="tabular cf-display-num text-[11px] text-ink-4">
                      0{index + 1}
                    </span>
                  </li>
                );
              })}
            </ol>
            <div className="mt-4 flex items-center gap-1.5 border-t border-line pt-3 text-[11px] text-ink-4">
              <Icon name="spark" className="h-3 w-3 shrink-0 text-ember-ink" />
              五段炉程由 Supervisor 编排 · QA 质量门自动把关
            </div>
          </Card>
        </motion.div>
      </div>

      {/* 四大工区：旅程导航条（壹→贰→叁→肆），把侧栏的信息架构在案头显性一次。
          导航不做延迟进场（不参与 stagger），即时呈现并保证后续区块动画不被卡住 */}
      <nav
        aria-label="四大工区导航"
        className="grid grid-cols-2 overflow-hidden rounded-lg border border-line bg-paper shadow-e1 md:grid-cols-4"
      >
        {JOURNEY.map((zone) => (
          <NavLink
            key={zone.label}
            to={zone.to}
            className="group flex items-center gap-3 border-b border-line px-4 py-4 transition-colors duration-(--motion-fast) ease-standard last:border-b-0 odd:border-r hover:bg-ember-tint/55 md:border-b-0 md:border-r md:last:border-r-0"
          >
            <span className="cf-display-num text-[23px] leading-none text-ember-ink-ink">
              {zone.numeral}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-[13.5px] font-semibold text-ink">{zone.label}</span>
              <span className="block truncate text-[11px] text-ink-3">{zone.hint}</span>
            </span>
            <Icon
              name="chevron"
              className="h-3.5 w-3.5 shrink-0 text-ink-4 transition-transform duration-(--motion-fast) ease-standard group-hover:translate-x-0.5 group-hover:text-ink-2"
            />
          </NavLink>
        ))}
      </nav>

      {/* 炉中三匠：三段领域智能体 */}
      <motion.div variants={RISE} className="flex flex-col gap-4">
        <SectionTitle
          title="炉中三匠"
          description="PReCon、FAlign、GImport 三段领域智能体接力，完成像素重建、切帧对齐与引擎导入。"
        />
        <Card bodyClassName="p-0">
          <div className="grid divide-y divide-line md:grid-cols-3 md:divide-x md:divide-y-0">
            {[
              {
                domain: "precon" as const,
                tone: "precon" as const,
                icon: "grid" as const,
                mark: "PReCon",
                name: "像素重建",
                text: "网格推断 · 调色板重建 · 轮廓修复 · 像素一致性检查",
              },
              {
                domain: "falign" as const,
                tone: "falign" as const,
                icon: "film" as const,
                mark: "FAlign",
                name: "切帧对齐",
                text: "锚点检测 · 运动相位对齐 · 根运动纠偏 · 时序检查",
              },
              {
                domain: "gimport" as const,
                tone: "gimport" as const,
                icon: "package" as const,
                mark: "GImport",
                name: "引擎导入",
                text: "图集 · 动画与预制体配置 · 包结构校验 · 一键导出 ZIP",
              },
            ].map((tech) => (
              <div
                key={tech.mark}
                className="group relative p-5 transition-colors duration-(--motion-base) ease-standard hover:bg-ember-tint/45"
              >
                <div className="flex items-center gap-2.5">
                  <Badge tone={tech.tone} icon={tech.icon}>
                    {tech.mark}
                  </Badge>
                  <span className="text-[15px] font-semibold">{tech.name}</span>
                </div>
                <p className="mt-2.5 text-xs leading-[18px] text-ink-3 [text-wrap:pretty]">{tech.text}</p>
              </div>
            ))}
          </div>
        </Card>
      </motion.div>
    </motion.div>
  );
}
