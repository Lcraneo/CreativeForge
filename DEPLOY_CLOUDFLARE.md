# CreativeForge：Cloudflare Pages + Containers 部署

本仓库采用两部分部署：

- **前端**：Cloudflare Pages，当前地址为 `https://creativeforge.pages.dev`。
- **后端**：Cloudflare Workers + Durable Object-managed Container。容器直接使用仓库根目录现有的 `Dockerfile`，在容器内运行 FastAPI（7860 端口）。

部署配置文件：

- `wrangler.jsonc`：Worker、Durable Object 和 Container 绑定。
- `cloudflare/worker.js`：HTTP / WebSocket 反向代理、容器启动探活、公共演示保护。
- 根目录 `package.json`：固定 Wrangler 版本与部署命令。

## 1. 创建后端 Worker

在 Cloudflare 控制台：

1. 打开 **Workers & Pages**，选择创建 Worker，并选择连接 Git 仓库。
2. 选择仓库 `Lcraneo/CreativeForge`。
3. Production branch 选择 `deploy/public-demo`。
4. Root directory 保持仓库根目录 `/`。
5. Build command 设置为：

   ```bash
   npm install --no-audit --no-fund
   ```

6. Deploy command 设置为：

   ```bash
   npm run deploy
   ```

7. 保存并启动首次部署。

Workers Builds 会执行 Wrangler 部署；Container 镜像由仓库根目录的 Dockerfile 构建。此流程不要求在本地电脑安装 Docker。首次容器镜像构建和实例初始化可能需要几分钟。

部署成功后，记录 Worker 的 `workers.dev` 地址，例如：

```text
https://creativeforge-api.<你的-workers-dev-子域>.workers.dev
```

不要把示例中的占位子域原样填写。

## 2. 把 Pages 前端连接到后端

打开 Cloudflare Pages 的 `creativeforge` 项目：

1. 进入 **Settings → Variables and Secrets**。
2. 在 Production 环境新增变量：

   - Name：`VITE_BACKEND_URL`
   - Value：上一步实际部署得到的 Worker HTTPS 地址，不要在末尾添加路径或斜杠。

3. 保存后，在 **Deployments** 中重新部署最新的 Pages 构建。

前端会自动用该地址访问 REST API，并从同一地址推导 WebSocket 地址。无需再单独配置 `VITE_WS_BACKEND_URL`。

如果以后给 Pages 绑定了自定义域名，还要同步更新 Worker 的 `STUDIO_CORS_ORIGINS`。

## 3. 配置 AI 模型密钥

公共演示模式不允许访客修改共享模型配置。模型密钥应保存在 Cloudflare Worker 的 Secret 中，而不是提交到 GitHub，也不要写进前端的 `VITE_*` 变量。

在 Worker 的 **Settings → Variables and Secrets** 中新增 Secret：

- Name：`DASHSCOPE_API_KEY`
- Value：你自己的 DashScope / 百炼 API Key

代码会在容器启动时读取该 Secret，并由现有的模型配置逻辑加载。若容器已经运行，更新 Secret 后需要等容器停止并重新启动，或重新部署后再测试。

可选模型变量（普通变量，不是密钥）：

- `DASHSCOPE_MODEL`
- `DASHSCOPE_CHAT_MODEL`
- `DASHSCOPE_SIZE`
- `DASHSCOPE_TIMEOUT`

未设置时使用项目现有的默认模型配置。当前容器以 `CF_AI_MODE=cloud` 运行，不会尝试调用容器本地 GPU。

## 4. 配置对象存储（正式公开前必须完成）

Cloudflare Container 的本地文件系统不能作为可靠的长期数据盘。没有对象存储时，容器重新创建或重启后，本地生成文件、历史记录和索引可能丢失。

项目已有 S3 兼容对象存储适配层。可在 Worker 的 Variables and Secrets 中配置一组通用变量：

- `STORAGE_PROVIDER`：支持 `oss`、`cos`、`kodo`、`obs`、`tos`、`bos`。
- `STORAGE_ACCESS_KEY`：Secret。
- `STORAGE_SECRET_KEY`：Secret。
- `STORAGE_REGION`：普通变量。
- `STORAGE_BUCKET`：普通变量。
- `STORAGE_ENDPOINT`：普通变量；使用厂商默认端点时可以留空。

也可以使用项目已有的七牛环境变量：`QINIU_ACCESS_KEY`、`QINIU_SECRET_KEY`、`QINIU_BUCKET_NAME`、`QINIU_REGION` 和可选的 `QINIU_ENDPOINT`。

**不要在未配置对象存储时把这个实例当作正式生产环境使用。** 部署后访问 `/api/health`，当返回的 `artifact_store` 为 `false` 时，说明产物同步尚未就绪。

设置完对象存储密钥后，重新启动容器，再次检查 `/api/health` 中的 `artifact_store`。

## 5. 公共演示保护

当前 Worker 配置了以下默认值，可在 `wrangler.jsonc` 的 `vars` 中调整：

- `CF_DAILY_GENERATION_LIMIT=5`：每个来源 IP 每个 UTC 自然日最多 5 次生成类请求，UTC 00:00 重置。
- `STUDIO_RATE_LIMIT=30`：后端每个 IP 每分钟最多 30 次写请求。
- `CF_CONTAINER_INSTANCE=standard-1`：容器实例规格。
- `CF_CONTAINER_INACTIVITY_MS=900000`：无活动 15 分钟后允许容器休眠。
- `STUDIO_CORS_ORIGINS`：默认只允许 `https://creativeforge.pages.dev`。

公共模式还会拦截访客对共享模型设置、对象存储配置、共享历史删除、版本回滚等管理性写操作。

每日额度按 IP 统计。同一校园网、公司网络或家庭网络下的访客可能共用额度；它是公共 Demo 的基础防滥用措施，不等同于实名用户配额或强身份认证。

**共享数据提醒：** 当前后端是单个公共演示实例，访客看到的是同一套演示数据和历史记录。不要上传个人隐私、商业机密或其他敏感文件。若要面向真实用户长期运营，需要进一步增加用户身份、租户隔离和独立资产空间。

## 6. 费用与规格

Cloudflare Containers 需要 Workers Paid 计划（当前基础计划为 **$5 USD/月**），容器运行时间、预留内存、磁盘和网络流量还可能产生额外费用。当前选择的 `standard-1` 为 0.5 vCPU、4 GiB 内存、8 GB 磁盘；容器按需启动并在空闲后休眠，但并非无限免费。

首次上线前请在 Cloudflare 控制台确认账户已开通付费计划，并查看实际用量与账单：

- [Cloudflare Containers 定价](https://developers.cloudflare.com/containers/platform/pricing/)
- [Cloudflare Containers 部署指南](https://developers.cloudflare.com/containers/guides/deploy/)
- [Wrangler 容器配置](https://developers.cloudflare.com/containers/configuration/wrangler/)

## 7. 部署验收

后端 Worker 部署完成后，访问：

```text
https://<你的-worker-地址>/api/health
```

预期返回 JSON，至少包含：

- `status: "ok"`
- `service: "creativeforge-studio"`
- `artifact_store`：对象存储是否已经配置成功

再打开 `https://creativeforge.pages.dev`，依次测试：

1. 页面加载与静态资源。
2. 后端健康检查。
3. 角色生成请求及 WebSocket 任务事件。
4. 生成资产图片读取。
5. 动画或场景生成。
6. 对象存储回填与容器重启后的历史恢复。

如果健康检查正常但前端请求失败，优先检查 Pages 的 `VITE_BACKEND_URL` 是否已设置并重新构建，以及 Worker 的 `STUDIO_CORS_ORIGINS` 是否包含当前 Pages 域名。
