import { DurableObject } from "cloudflare:workers";

const CONTAINER_PORT = 7860;
const HEALTH_PATH = "/api/health";
const DEFAULT_INSTANCE = "standard-1";
const DEFAULT_INACTIVITY_TIMEOUT_MS = 15 * 60 * 1000;
const STARTUP_ATTEMPTS = 120;
const STARTUP_RETRY_MS = 500;
const DEFAULT_DAILY_GENERATION_LIMIT = 5;

const GENERATION_PATHS = new Set([
  "/api/tasks",
  "/api/prompt/enhance",
  "/api/prompt/enhance/tasks",
  "/api/design/front",
  "/api/design/views",
  "/api/design/cutout",
  "/api/animation",
  "/api/animation/tasks",
  "/api/animation/batch-actions",
  "/api/animation/preview-frame",
  "/api/animation/sequence",
  "/api/animation/analyze",
  "/api/scenes",
  "/api/pve/enemies/generate",
  "/api/showcase",
]);

const GENERATION_PATH_PATTERNS = [
  /^\/api\/scenes\/[^/]+\/background$/,
  /^\/api\/pve\/enemies\/[^/]+\/retry$/,
  /^\/api\/pve\/enemies\/[^/]+\/actions\/[^/]+\/rebuild$/,
];

function isGenerationRequest(request) {
  if (request.method !== "POST") return false;
  const path = new URL(request.url).pathname;
  return (
    GENERATION_PATHS.has(path) ||
    GENERATION_PATH_PATTERNS.some((pattern) => pattern.test(path))
  );
}

/**
 * Public demo mode: visitors share one backend instance, so block endpoints
 * that would let an anonymous visitor replace shared model/storage settings
 * or destroy another visitor's shared demo data.
 */
function isBlockedPublicMutation(request) {
  const method = request.method.toUpperCase();
  const path = new URL(request.url).pathname;
  const mutating = ["POST", "PUT", "PATCH", "DELETE"].includes(method);

  if (!mutating) return false;
  if (path.startsWith("/api/storage/")) return true;
  if (path.startsWith("/api/settings/model")) return true;
  if (path === "/api/open-folder") return true;

  if (
    method === "DELETE" &&
    (path === "/api/history" ||
      path.startsWith("/api/history/") ||
      path.startsWith("/api/scenes/") ||
      path.startsWith("/api/pve/enemies/"))
  ) {
    return true;
  }

  if (
    method === "POST" &&
    (path === "/api/versions/rollback" ||
      path === "/api/versions/tag" ||
      path === "/api/assets/review" ||
      /^\/api\/animation\/[^/]+\/facing-review$/.test(path))
  ) {
    return true;
  }

  return false;
}

function allowedOrigins(env) {
  return String(env.STUDIO_CORS_ORIGINS || "")
    .split(",")
    .map((origin) => origin.trim())
    .filter(Boolean);
}

function jsonError(request, env, status, detail, extraHeaders = {}) {
  const headers = new Headers({
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    ...extraHeaders,
  });

  const origin = request.headers.get("Origin");
  if (origin && allowedOrigins(env).includes(origin)) {
    headers.set("Access-Control-Allow-Origin", origin);
    headers.set("Access-Control-Allow-Credentials", "true");
    headers.set("Access-Control-Allow-Methods", "GET,POST,PUT,PATCH,DELETE,OPTIONS");
    headers.set("Access-Control-Allow-Headers", "Authorization,Content-Type");
    headers.append("Vary", "Origin");
  }

  return new Response(JSON.stringify({ detail }), { status, headers });
}

function isNonEmptyString(value) {
  return typeof value === "string" && value.length > 0;
}

export class CreativeForgeContainer extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.env = env;
    this.starting = undefined;

    // A Durable Object can be re-instantiated while its container is still
    // running. Re-apply the inactivity timeout in that case.
    if (ctx.container.running) {
      void ctx.blockConcurrencyWhile(() =>
        ctx.container.setInactivityTimeout(this.inactivityTimeoutMs()),
      );
    }
  }

  inactivityTimeoutMs() {
    const configured = Number.parseInt(
      this.env.CF_CONTAINER_INACTIVITY_MS || "",
      10,
    );
    return Number.isFinite(configured) && configured > 0
      ? Math.min(configured, 6 * 60 * 60 * 1000)
      : DEFAULT_INACTIVITY_TIMEOUT_MS;
  }

  async fetch(request) {
    if (isBlockedPublicMutation(request)) {
      return jsonError(
        request,
        this.env,
        403,
        "此操作在 CreativeForge 公共演示环境中已禁用。",
      );
    }

    if (isGenerationRequest(request)) {
      const limit = this.dailyGenerationLimit();
      if (limit > 0) {
        const quota = await this.consumeDailyQuota(request, limit);
        if (!quota.allowed) {
          const now = new Date();
          const nextUtcDay = Date.UTC(
            now.getUTCFullYear(),
            now.getUTCMonth(),
            now.getUTCDate() + 1,
          );
          const retryAfter = Math.max(
            1,
            Math.ceil((nextUtcDay - now.getTime()) / 1000),
          );
          return jsonError(
            request,
            this.env,
            429,
            `演示版今日生成次数已用完（每个 IP 每日最多 ${limit} 次，UTC 00:00 重置）。`,
            {
              "Retry-After": String(retryAfter),
              "X-Demo-Quota-Limit": String(limit),
              "X-Demo-Quota-Remaining": "0",
            },
          );
        }
      }
    }

    this.starting ??= this.startAndWaitForPort().finally(() => {
      this.starting = undefined;
    });
    await this.starting;

    // Preserve the original path, query string, body, and WebSocket upgrade.
    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");

    return this.ctx.container.getTcpPort(CONTAINER_PORT).fetch(forwarded);
  }

  dailyGenerationLimit() {
    const configured = Number.parseInt(
      this.env.CF_DAILY_GENERATION_LIMIT || "",
      10,
    );
    return Number.isFinite(configured)
      ? Math.max(0, configured)
      : DEFAULT_DAILY_GENERATION_LIMIT;
  }

  async consumeDailyQuota(request, limit) {
    // Cloudflare sets cf-connecting-ip at the edge. Only a one-way digest is
    // stored; raw visitor IP addresses are not written to Durable Object data.
    const ip = request.headers.get("cf-connecting-ip") || "unknown";
    const digest = await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(ip),
    );
    const fingerprint = Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("")
      .slice(0, 32);

    const today = new Date().toISOString().slice(0, 10);
    const key = `public-demo-quota:${fingerprint}`;

    return this.ctx.storage.transaction(async (transaction) => {
      const previous = await transaction.get(key);
      const used =
        previous && previous.day === today
          ? Math.max(0, Number(previous.used) || 0)
          : 0;

      if (used >= limit) {
        return { allowed: false, used };
      }

      const nextUsed = used + 1;
      await transaction.put(key, { day: today, used: nextUsed });
      return { allowed: true, used: nextUsed };
    });
  }

  containerEnvironment() {
    const env = {
      PORT: String(CONTAINER_PORT),
      PYTHONPATH: "/app",
      PYTHONUNBUFFERED: "1",
      STUDIO_CORS_ORIGINS:
        this.env.STUDIO_CORS_ORIGINS || "https://creativeforge.pages.dev",
      STUDIO_RATE_LIMIT: this.env.STUDIO_RATE_LIMIT || "30",
      CF_AI_MODE: this.env.CF_AI_MODE || "cloud",
    };

    // Model credentials and object-storage credentials are Cloudflare Worker
    // secrets/variables. They are passed only to the container at startup.
    const optionalKeys = [
      "DASHSCOPE_API_KEY",
      "AI_API_KEY",
      "DASHSCOPE_MODEL",
      "DASHSCOPE_CHAT_MODEL",
      "DASHSCOPE_SIZE",
      "DASHSCOPE_TIMEOUT",
      "STORAGE_PROVIDER",
      "STORAGE_ACCESS_KEY",
      "STORAGE_SECRET_KEY",
      "STORAGE_REGION",
      "STORAGE_BUCKET",
      "STORAGE_ENDPOINT",
      "QINIU_ACCESS_KEY",
      "QINIU_SECRET_KEY",
      "QINIU_BUCKET_NAME",
      "QINIU_REGION",
      "QINIU_REGION_CODE",
      "QINIU_ENDPOINT",
      "CF_ARTIFACT_SYNC",
    ];

    for (const key of optionalKeys) {
      if (isNonEmptyString(this.env[key])) {
        env[key] = this.env[key];
      }
    }

    return env;
  }

  async startAndWaitForPort() {
    const container = this.ctx.container;

    if (!container.running) {
      container.start({
        image: container.images.base,
        instance: this.env.CF_CONTAINER_INSTANCE || DEFAULT_INSTANCE,
        enableInternet: true,
        env: this.containerEnvironment(),
      });
    }

    await container.setInactivityTimeout(this.inactivityTimeoutMs());
    const port = container.getTcpPort(CONTAINER_PORT);
    let lastError;

    for (let attempt = 0; attempt < STARTUP_ATTEMPTS; attempt += 1) {
      try {
        const response = await port.fetch(
          `http://container${HEALTH_PATH}`,
          { signal: AbortSignal.timeout(1500) },
        );
        await response.body?.cancel();
        if (response.ok) return;
        lastError = new Error(
          `CreativeForge health check returned HTTP ${response.status}`,
        );
      } catch (error) {
        lastError = error;
      }
      await scheduler.wait(STARTUP_RETRY_MS);
    }

    throw new Error(
      "CreativeForge container did not become ready on port 7860.",
      { cause: lastError },
    );
  }
}

export default {
  fetch(request, env) {
    return env.CREATIVEFORGE_CONTAINER.getByName("public-demo").fetch(request);
  },
};
