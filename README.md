# CreativeForge

> [打开 CreativeForge ↗](https://creativeforge.pages.dev/) · [试玩舞台](https://creativeforge.pages.dev/playtest) · [开发者主页](https://lcraneo.github.io/)


CreativeForge 是一个面向游戏开发的 AI 资产生产工作台。用户输入自然语言创意，
由智能体完成规划与调度，再通过像素重建、动画对齐、引擎导入、场景编译和试玩管线，
生成可进入 Unity、Cocos 或 Godot 的角色、动画和工程资产。

项目以 `CreativeAsset` 契约串联设计、生成、检查、动效、试玩和导出流程，目标是把
「创意描述」转化为可检查、可试玩、可导出的游戏资源。

## 核心功能

- **创意到资产的智能体编排**：Supervisor 负责规划，Art / Animation / Engine / QA / Memory
  等 Agent 分工执行，任务通过 WebSocket 流式反馈，断线自动回退到 REST 轮询。
- **2D 角色与动画**：像素重建（PReCon）、动画对齐（FAlign）、八方向精灵生成，
  支持一次性动作与循环动作的帧序列产物。
- **3D 资产管线**：三视图生成、网格生成、骨架绑定与校验，产出可在引擎中使用的模型资产。
- **场景与关卡**：场景编译、场景背景与 PVE 敌人配置，支持多场景档案管理。
- **引擎导入与导出**：GImport 适配 Unity、Cocos、Godot，导出可直接打开的游戏工程。
- **质量与展示**：内置质量检查、试玩展示页与基准评测脚本。
- **可插拔的外部能力**：模型服务与云生成适配层，支持接入自有模型端点或云厂商能力，
  未配置时使用内置的确定性管线。

## 技术栈

- 前端：React 18、TypeScript、Vite、Tailwind CSS
- 后端：FastAPI、REST API、WebSocket
- 智能体：Supervisor 规划与多 Agent 调度
- 资产管线：PReCon、FAlign、GImport、2D 动画、3D 管线
- 外部能力：模型服务与云生成适配层

## 环境要求

- Python 3.11+
- Node.js 20.19+、22.13+ 或 24+（推荐 22 LTS）
- npm

以下命令均从仓库根目录执行。

## 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
npm --prefix studio/frontend install
```

macOS / Linux 激活虚拟环境：

```bash
source .venv/bin/activate
```

## 启动

### 单进程模式（8600 端口）

由后端托管 `studio/frontend/dist` 中已构建的前端，适合本地完整运行或演示。
首次启动前需要先构建前端：

```powershell
npm --prefix studio/frontend run build
python -m studio.backend.main --host 127.0.0.1 --port 8600
```

启动后访问 <http://127.0.0.1:8600/>。

### 开发模式（5173 + 8600）

`5173` 是 Vite 开发服务器，支持前端热更新；后端仍需运行在 `8600`。

终端一，启动后端：

```powershell
python -m studio.backend.main --host 127.0.0.1 --port 8600
```

终端二，启动前端：

```powershell
npm --prefix studio/frontend run dev
```

启动后访问 <http://127.0.0.1:5173/>。Vite 会将 `/api` 和 `/ws` 代理到
`http://127.0.0.1:8600`，如需连接其他后端地址可设置 `VITE_BACKEND`。

### 开屏动画

访问地址中的哈希片段决定是否显示开屏动画：`/#opening` 强制显示，`/#noopening`
强制跳过；无片段时按本地存储记录判断，默认每天显示一次。播放期间可按 `Esc`、
`Enter` 或点击页面跳过。

## 配置

后端默认使用内置确定性管线即可运行。需要接入真实模型能力时，复制
`studio/backend/.env.example` 为 `studio/backend/.env` 并填写模型服务地址与密钥；
也可以在「设置 → 模型设置」中配置，密钥只保存在本地，不进入仓库。

常用环境变量：

| 变量 | 说明 |
| --- | --- |
| `MODEL_ENABLED` | 是否启用外部模型服务，默认 `false` |
| `MODEL_PROVIDER` / `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME` | 模型服务接入信息 |
| `STUDIO_AUTH_TOKEN` | 设置后 `/api` 与 `/ws` 要求令牌鉴权 |
| `STUDIO_CORS_ORIGINS` | CORS 白名单，默认仅本机 5173 / 8600 |
| `STUDIO_RATE_LIMIT` | 每分钟每 IP 写请求上限，`0` 表示关闭 |
| `STORAGE_*` / `QINIU_*` | 产物对象存储配置，未配置时全部 no-op |

## 安全提示

前端不应写入 `VITE_STUDIO_TOKEN`：所有 `VITE_*` 值都会进入浏览器 bundle。需要鉴权时，
由使用者在前端设置页输入令牌，后端通过 `STUDIO_AUTH_TOKEN` 校验。

REST、生成资源和 WebSocket 使用同一个后端源站；WebSocket 不可用时，任务流会自动回退到
REST 轮询。

## 测试与检查

```powershell
.\.venv\Scripts\python.exe tests\run_tests.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\release\run_release_tests.py
npm --prefix studio/frontend run typecheck
npm --prefix studio/frontend run lint
npm --prefix studio/frontend run test
npm --prefix studio/frontend run build
```

若页面提示「前端构建已过期」，说明前端源码比 `studio/frontend/dist` 中的构建产物新，
重新执行 `npm --prefix studio/frontend run build` 后强制刷新浏览器即可。

## 目录结构

```text
studio/frontend/       React 工作台
studio/backend/        FastAPI、智能体运行时与业务服务
agent/  agents/        智能体规划与多 Agent 编排
precon/                像素重建
falign/                动画对齐
gimport/               引擎导入
artgen/                2D 生成与动画
three_d/               3D 网格、绑定与提供方适配
adapters/              模型、云服务和 OneTake 适配
core/  protocol/       核心接口与 Agent 协议
schemas/  packages/    CreativeAsset 契约
benchmark/  tests/     质量评测与测试
examples/  games/      示例和浏览器演示
```

## 关于本仓库

公开试玩版提供两个可选角色、两个跑酷场景和四个三关战役。角色动作与背景位于
`studio/frontend/public/play/`，关卡和资源索引位于 `studio/frontend/src/pages/publicPlay.json`。
线上使用与工作台相同的跑酷和战斗逻辑。试玩无需后端，也不开放生成或编辑功能。

正式站由 `deploy/public-demo` 分支发布。打开工作台后，从侧栏进入「试玩舞台」，
可直接操控黑衣女孩，或在右侧角色栏切换到雾蓝巡游剑士。
其他站点可在构建时设置
`VITE_PUBLIC_PLAY=true` 并将前端路由回退至 `index.html`。本地默认运行完整工作台，
需要按上面的步骤配置后端。请勿提交原始历史、上传目录、模型配置或密钥。
