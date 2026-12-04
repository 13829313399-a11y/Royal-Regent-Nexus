<!-- Repository presentation assets: docs/readme/. Keep business claims aligned with PROJECT_MEMORY.md. -->
<p align="center">
  <img src="docs/readme/royal-regent-logo.png" alt="Royal Regent Nexus 双 R 标识" width="112" height="112">
</p>

<p align="center">
  <img src="docs/readme/nexus-hero.svg" alt="Royal Regent Nexus | Enterprise Operations Platform | Six factory sites, connected workflows, governed access" width="100%">
</p>

<h1 align="center">集团运营与协同平台</h1>

<p align="center">
  <strong>Royal Regent Nexus · 连接人员、业务、设备与数据</strong><br>
  面向集团与河源六个厂区的内部综合管理系统
</p>

<p align="center">
  <a href="#项目概览">项目概览</a> ·
  <a href="#业务版图">业务版图</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#开发与验证">开发与验证</a> ·
  <a href="#文档导航">文档导航</a>
</p>

<p align="center">
  <img src="docs/readme/technology-stack.svg" alt="Vue 3 · TypeScript · Vite · Tailwind CSS · FastAPI · PostgreSQL · Docker · Python" width="100%">
</p>

---

## 项目概览

**Royal Regent Nexus** 将分散的部门业务、文档处理、生产记录与协作入口汇入统一工作空间。围绕订单、物料、生产、质量与审批等业务，逐步建立可追溯、可授权、可维护的数字化流程。

| 🏭 集团与六厂 | 🔗 业务协同 | 🛡️ 权限治理 |
| :--- | :--- | :--- |
| 华康 A / B / C / D、华登、华兴，另设集团范围。 | 订单确认、采购、收发、报工、验货及事项处理等按所属业务域衔接。 | 服务端会话、任职与权限共同决定可访问范围，按明确授权进行跨厂操作。 |

| 🧾 文档数字化 | ⚙️ 设备与生产 | ✨ 智能工作空间 |
| :--- | :--- | :--- |
| Excel / PDF 等文件处理、原件留存、在线文档及异步任务。 | 啤办、裁床、喷油、3D 与 UV 等独立业务域，结合相应现场连接能力。 | 集团门户、成员目录、消息、审批工作台、通知与曜灵助手。 |

> [!NOTE]
> 本 README 是仓库概览，不是生产环境功能清单或上线验收证明。模块可用性取决于厂区、权限、功能开关及环境配置；首页包含示例指标，部分目录项为占位。实际能力以注册路由、服务端实现、测试和对应验收为准。

## 业务版图

| 业务域 | 主要能力与入口 | 专题 |
| :--- | :--- | :--- |
| 🧭 平台与协作 | 集团运营总览、部门门户、账号与 IAM、成员目录、私信、通知及审批工作台、曜灵助手 | [平台与工作台](docs/project-memory/platform.md) |
| 📑 订单与商务 | 客户订单中心、PO 导入与确认、内部报价协作、客价转换、大陆发票 | [报价与订单](docs/project-memory/commerce.md) |
| 📦 采购与仓储 | 纸箱采购与供应商协同、布料仓、半成品仓、工程 BOM、物料计划与采购 | [采购与物料](docs/project-memory/warehouse.md) |
| 🏭 生产管理 | 啤办与胶料、华康 C 裁床、喷油生产、华康 A 3D 打印与 UV 打印 | [生产与质量](docs/project-memory/production.md) |
| 🔬 质量管理 | QC 验货排期、验货记录、审核、报表、移动验货及箱唛核验 | [QC 专题](docs/business/qc-department-integration.md) |
| 🧰 公共工具与走货 | 文档处理、在线文档、图片翻译、箱唛、印尼票据核对及印尼走货明细 | [文档与走货](docs/project-memory/documents-and-shipping.md) |

**当前边界：** 四厂共用注塑排产入口。华兴 V1 支持日计划、辅助排产和智能排产，默认关闭，启用后按本厂岗位授权访问。其余三厂保留占位入口。旧排程域已退役；啤办仍使用独立的 `/api/injection` 业务接口。送印尼物料已下线。设备控制、现场验收及曜灵接入能力须按专题核实，不由页面入口推定。更多信息见 [项目记忆](PROJECT_MEMORY.md)。

<details>
<summary><strong>主要页面入口（按实际权限开放）</strong></summary>

| 路径 | 用途 |
| :--- | :--- |
| `/` | 集团运营总览 |
| `/modules` | 部门模块目录 |
| `/workbench` | 业务审批工作台 |
| `/notifications` | 事项工作台 |
| `/people` · `/messages` | 成员目录与私信 |
| `/tools` · `/online-documents` | 公共工具与在线文档 |
| `/system` | 账号与权限管理入口 |

完整页面注册、跳转和权限约定见 [src/router/index.ts](src/router/index.ts) 与 [pageAccessPolicy.ts](src/config/pageAccessPolicy.ts)。

</details>

## 系统架构

主站采用 Vue 与 FastAPI 分层架构，业务服务按领域组织，文档长任务由独立 worker 执行；外部设备和独立子应用按各自的接入与部署契约运行。

```mermaid
flowchart TD
    U["集团 / 厂区用户"] --> WEB["Vue 3 · Vite · TypeScript"]
    WEB --> API["FastAPI · 业务 API"]
    API --> IAM["会话 / IAM / 厂区授权"]
    API --> DOMAIN["业务域服务"]
    DOMAIN --> DB[("PostgreSQL / 受支持的本地 SQLite")]
    DOMAIN --> FILES["受管文件与原件"]
    API --> JOBS["文档任务"]
    JOBS --> WORKER["独立 document-tools-worker"]
    WORKER --> FILES
    EDGE["3D / UV 现场连接器"] --> API
    classDef entry fill:#e0f4ef,stroke:#178677,color:#123b36
    classDef core fill:#0b4b49,stroke:#42b6a5,color:#f2fffc
    classDef store fill:#e8eff7,stroke:#6c98bf,color:#17364e
    class U,WEB,EDGE entry
    class API,IAM,DOMAIN,JOBS,WORKER core
    class DB,FILES store
```

<sub>架构示意图仅展示主要逻辑关系，不代表具体生产部署拓扑、连接器协议或启用状态。</sub>

### 技术栈

| 层级 | 技术 |
| :--- | :--- |
| 前端 | Vue 3、TypeScript、Vite、Vue Router、Pinia、Axios |
| UI 与图标 | Tailwind CSS v4、shadcn-vue、reka-ui、@lucide/vue |
| 后端 | Python、FastAPI、Uvicorn、SQLAlchemy、Alembic |
| 数据与文件 | 生产 PostgreSQL；本地按支持范围使用 SQLite；受管私有文件目录 |
| 测试 | Vitest、Vue Test Utils、vue-tsc、pytest |
| 构建与部署 | Docker / Compose、Nginx、独立 worker、按模块配置的边缘连接器 |

依赖版本以 [package.json](package.json)、[backend/requirements.txt](backend/requirements.txt) 和 Dockerfile 为准。

<details>
<summary><strong>仓库结构 · Repository Map</strong></summary>

```text
Royal-Regent-Nexus/
├── src/                    # Vue 主站
│   ├── features/           # 业务功能
│   ├── views/              # 页面入口
│   ├── components/         # 共享组件与业务组件
│   ├── router/             # 路由注册
│   ├── stores/             # Pinia 状态
│   └── api/                # API 客户端
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI 接口
│   │   ├── services/       # 领域服务
│   │   ├── models/         # 数据模型
│   │   └── workers/        # 后台任务
│   ├── alembic/            # 数据库迁移
│   └── tests/              # 后端测试
├── services/               # 独立业务子应用
├── edge/                   # 现场连接器与代理
├── shinobu-web/            # 图片翻译子工程
├── deploy/                 # 部署与现场交付
├── scripts/                # 开发、构建、验证脚本
├── docs/                   # 业务合同、运行手册与历史归档
├── AGENTS.md               # 开发与 Agent 约定
├── PROJECT_MEMORY.md       # 长期项目事实
└── DESIGN.md               # 设计系统
```

</details>

## 快速开始

以下针对 Windows PowerShell 本地开发。容器构建基线为 Node.js 24、Python 3.13；本地 Python 以已有兼容环境和项目依赖为准。

### 01 · 准备工作区

在已检出的仓库根目录执行前端依赖安装（仅在新工作区或依赖变更时需要）：

```powershell
npm ci
```

后端需准备兼容的 Python 虚拟环境并安装 `backend/requirements.txt` 中的依赖。配置字段参考 [backend/.env.example](backend/.env.example)，实际 `backend/.env`、数据库及私有文件目录必须使用经授权的开发环境配置，不得直接复用未经确认的生产数据库。

> [!IMPORTANT]
> 已有工作区应保留原配置。启动前完成必要的数据库备份与明确迁移；不要为启动而重置数据库、覆盖配置或未经确认运行迁移。缺少已配置的数据库文件时，本地启动器会拒绝创建空库。

### 02 · 一键启动（Windows 推荐）

```powershell
npm run dev:local
npm run dev:status
```

| 服务 | 本地入口 |
| :--- | :--- |
| Vue 主站 | [http://127.0.0.1:5173/](http://127.0.0.1:5173/) |
| FastAPI | [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) |
| 文档处理 worker | 通过 `npm run dev:status` 检查 |

启动器读取当前工作区的 `backend/.env`，保留已配置数据库、私有文件目录与功能开关，不执行迁移、重置或 Git 拉取。前端、API 和 worker 全部健康才报告就绪；重复运行会复用已在线实例。后台日志和进程身份保存在 Git 忽略的 `.local-dev/`，允许当前工作区存在未提交修改。

停止由启动器管理且身份仍一致的进程及其子进程：

```powershell
npm run dev:stop
```

启动前已运行的服务不会被接管或停止。停止运行中的 worker 会中断当前处理；原件和任务仍保留，之后按既有租约与重试规则恢复。

<details>
<summary><strong>手动分终端启动 / 指定 Python 环境</strong></summary>

终端一：启动 Vite（`npm run dev:web` 也可启动同一前端）。

```powershell
npm run dev
```

终端二：若当前工作区使用 `backend/.venv`，独立启动 API。

```powershell
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

手动启动前端与 API 不等于启动独立文档 worker；涉及文档任务时优先使用一键入口。

启动器优先使用本工作区 `backend/.venv312` 或 `.venv`，河源多工作区环境也可复用同级 `Royal-Regent-Nexus/backend/.venv312`。需要指定其他 Python 时：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/local-dev.ps1 -Python 'C:\path to venv\Scripts\python.exe'
```

`scripts/start-latest-main-dev.ps1` 保留最新 main、工作区与端口检查，通过后调用同一启动入口。

</details>

### 03 · 构建与预览

完整构建还依赖图片翻译与大陆发票子工程。首次构建先分别安装依赖：

```powershell
npm ci --prefix shinobu-web
npm ci --prefix services/mainland-invoice
npm run build
npm run preview
```

根构建会先校验助手帮助注册和 Tailwind 扫描边界，再完成 Vue 类型检查、Vite 构建及两个子工程构建。独立服务的运行配置、模型安装和生产发布不由前端预览替代。

## 开发与验证

| 命令 | 用途 |
| :--- | :--- |
| `npm run typecheck:app` | 应用类型检查 |
| `npm run typecheck:test` | 测试 TypeScript 工程检查 |
| `npm run test:unit` | 主站 Vitest 测试 |
| `npm run test:unit -- <测试路径>` | 定向回归 |
| `npm run check:assistant-help` | 助手帮助注册检查 |
| `npm run check:tailwind-sources` | Tailwind 扫描边界检查 |
| `npm run test:task-lifecycle` | 开发任务生命周期工具测试 |
| `npm run build` | 完整前端与子工程构建 |

后端测试使用项目实际 Python 环境，从对应的 `backend/tests/` 测试入手。不要以仅前端构建或模拟数据测试替代现场业务验收。

### Agent 协作与质量闭环

```mermaid
flowchart LR
    A["需求与源码核对"] --> B["业务合同 / UI 简报"]
    B --> C["分阶段实现"]
    C --> D["定向测试与验收"]
    D --> E["独立复核"]
    E --> F["外部交叉审核"]
    F --> G["知识沉淀与归档"]
    E -. 返工 .-> C
    F -. 返工 .-> C
```

开发者及 AI Agent 在修改项目前先阅读 [AGENTS.md](AGENTS.md) 和 [PROJECT_MEMORY.md](PROJECT_MEMORY.md)，按 [主题索引](docs/agent-routing/context-index.md) 查证实际实现。复杂或跨模块任务沿用 [任务生命周期](docs/agent-routing/task-lifecycle.md)，仅沉淀长期业务事实与有效技术约束。UI 变更遵循 [DESIGN.md](DESIGN.md) 和 [前端工作流](docs/frontend/WORKFLOWS.md)，按任务适用范围进行视觉验证与设计评审。

## 文档导航

| 文档 | 阅读目的 |
| :--- | :--- |
| [AGENTS.md](AGENTS.md) | 开发约定、验证、Git 与 Agent 规则 |
| [PROJECT_MEMORY.md](PROJECT_MEMORY.md) | 现行业务事实、架构与安全边界 |
| [DESIGN.md](DESIGN.md) | 品牌、布局、交互与设计质量 |
| [主题索引](docs/agent-routing/context-index.md) | 按业务定位合同、源码与回归测试 |
| [仓库地图](docs/agent-routing/repo-map.md) | 工程入口与实际可用命令 |
| [任务生命周期](docs/agent-routing/task-lifecycle.md) | 开发任务、复核、验收与归档 |
| [现网发布手册](docs/aliyun-docker-deploy.md) | Compose 组合、备份、冻结点、发布与回退 |
| [3D 打印专题](docs/three-d-printing-deployment.md) · [现场交接](deploy/three-d-printing/README.md) | 设备接入、迁移核对与现场边界 |
| [历史归档](docs/archive/README.md) | 历史交接、实施报告与验收记录 |

## 安全与维护

本仓库用于内部业务开发与维护。不得将真实客户数据、生产单据、凭证、密钥、设备网络地址、数据库备份或未经脱敏的截图加入 README 展示素材。所有授权、现场操作及发布以实际环境和批准范围为准。

README 中的封面与技术栈图标位于 [docs/readme/](docs/readme/)，使用本地 SVG，可在 GitHub 随当前分支渲染，无须外部徽章服务。其品牌图形为本 README 的装饰性示意，不是替换应用现有集团标识的设计。

---

<p align="center">
  <strong>ROYAL REGENT NEXUS</strong><br>
  <sub>一体化工作空间 · 可追溯业务流程 · 持续演进的企业数字化平台</sub>
</p>
