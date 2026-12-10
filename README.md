<!-- Keep business claims aligned with PROJECT_MEMORY.md. All artwork is local to docs/readme/. -->
<a name="集团运营与协同平台"></a>
<h1 align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/nexus-hero.svg#still">
    <img src="docs/readme/nexus-hero.svg" alt="Royal Regent Nexus · 集团运营与协同平台" width="100%">
  </picture>
</h1>

<p align="center">
  <strong>从订单到出货，集团与六厂在此协同。</strong><br>
  <sub>One workspace for six factories, from order to shipment.</sub>
</p>

<p align="center">
  <a href="#项目概览">概览</a> ·
  <a href="#业务版图">业务</a> ·
  <a href="#系统架构">架构</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#开发与验证">验证</a> ·
  <a href="#文档导航">文档</a> ·
  <a href="#安全与维护">安全</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/technology-stack.svg#still">
    <img src="docs/readme/technology-stack.svg" alt="Vue 3、TypeScript、Vite、Tailwind CSS v4、Pinia、FastAPI、Python、SQLAlchemy、Alembic、PostgreSQL、Docker、Vitest" width="100%">
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

## 项目概览

**Royal Regent Nexus** 是面向集团与河源六个厂区的内部运营与协同平台，连接人员、业务、设备与数据。各部门在同一工作空间处理订单、物料、生产、质量与审批事项，逐步建立可追溯、可授权、可维护的业务流程。

<table>
  <tr>
    <td width="33%" valign="top"><strong>集团与六厂</strong><br>华康 A / B / C / D、华登、华兴，另设集团范围。</td>
    <td width="34%" valign="top"><strong>业务协同</strong><br>按业务域衔接订单确认、采购、收发、报工、验货与事项处理。</td>
    <td width="33%" valign="top"><strong>权限治理</strong><br>服务端核验会话、任职、权限和厂区。跨厂操作须明确授权。</td>
  </tr>
  <tr>
    <td width="33%" valign="top"><strong>文档数字化</strong><br>Excel 与 PDF 处理、原件留存、在线文档和异步任务。</td>
    <td width="34%" valign="top"><strong>设备与生产</strong><br>啤办、裁床、喷油、3D 与 UV 各有业务域，现场设备按模块接入。</td>
    <td width="33%" valign="top"><strong>智能工作空间</strong><br>集团门户、成员目录、消息、审批工作台、通知和曜灵助手。</td>
  </tr>
</table>

> [!NOTE]
> 本 README 是仓库概览，不是生产环境功能清单或上线验收证明。模块可用性取决于厂区、权限、功能开关及环境配置；首页包含示例指标，部分目录项为占位。实际能力以注册路由、服务端实现、测试和对应验收为准。

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

## 业务版图

| 业务域 | 主要能力与入口 | 专题 |
| :--- | :--- | :--- |
| 平台与协作 | 集团运营总览、部门门户、账号与 IAM、成员目录、私信、通知及审批工作台、曜灵助手 | [平台与工作台](docs/project-memory/platform.md) |
| 订单与商务 | 客户订单中心、PO 导入与确认、内部报价协作、客价转换、大陆发票 | [报价与订单](docs/project-memory/commerce.md) |
| 采购与仓储 | 纸箱采购与供应商协同、布料仓、半成品仓、工程 BOM、物料计划与采购 | [采购与物料](docs/project-memory/warehouse.md) |
| 生产管理 | 啤办与胶料、华康 C 裁床、喷油生产、华康 A 3D 打印与 UV 打印 | [生产与质量](docs/project-memory/production.md) |
| 质量管理 | QC 验货排期、验货记录、审核、报表、移动验货及箱唛核验 | [QC 专题](docs/business/qc-department-integration.md) |
| 公共工具与走货 | 文档处理、在线文档、图片翻译、箱唛、印尼票据核对及印尼走货明细 | [文档与走货](docs/project-memory/documents-and-shipping.md) |

### 四厂注塑排产

华兴、华登、华康 A 和华康 B 共用[注塑排产入口](docs/project-memory/production.md#injection)。服务端通过 `/api/injection-planning` 核验登录会话和厂区。以下开关默认均关闭，实际开放范围以环境配置和有效授权为准。

- **员工操作**（`INJECTION_PLANNING_EMPLOYEE_OPERATIONS_ENABLED`）临时开启后，在职内部员工可在选定厂区导入、确认映射、修改及发布日计划、办理成本、下载原件、报工和执行其余注塑操作。系统记录厂区和实际办理人，显式拒绝、版本、业务校验与发布条件仍生效。
- **员工查看**（`INJECTION_PLANNING_EMPLOYEE_READ_ENABLED`）可独立开放四厂已发布的车间看板和生产历史。关闭员工操作后，仍可保留查看。
- **华兴试点**（`INJECTION_PLANNING_HUAXING_ENABLED`）沿用岗位授权。关闭员工操作后，日常操作恢复试点范围。华兴 V1 支持日计划、辅助排产和智能排产，各项仍受相应配置与权限约束。其余三厂未启用时保留「待启用」入口，真实样本与现场接管须逐厂核实。

旧排程 API 和专属业务授权已退役。啤办沿用独立的 `/api/injection`。业务部使用「印尼走货明细」，原「送印尼物料」已下线，历史数据保留。设备控制、现场验收和曜灵接入须按专题核实，不能仅凭页面入口判断。详见[项目记忆](PROJECT_MEMORY.md)。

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

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

## 系统架构

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/architecture-flow.svg#still">
    <img src="docs/readme/architecture-flow.svg" alt="集团和六厂用户经 Vue 主站访问 FastAPI，3D 与 UV 连接器直接接入 API。业务域服务和独立文档 worker 使用数据库及受管文件。" width="100%">
  </picture>
</p>

主站通过 FastAPI 访问各业务域。服务端用 `AuthSession` 和 IAM 核验用户身份、任职及厂区范围。3D 与 UV 现场连接器按各自协议接入，独立子应用按各自契约部署。文档长任务由独立的 `document-tools-worker` 从数据库领取，原件和处理结果保存在受管目录。

<details>
<summary><strong>展开架构图与 Mermaid 源码</strong></summary>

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

</details>

<sub><a href="docs/readme/architecture-flow.svg">单独查看架构图</a> · 图中仅展示主要逻辑关系，不代表具体生产部署拓扑、连接器协议或启用状态。</sub>

### 技术栈

| 层级 | 技术 |
| :--- | :--- |
| 前端 | Vue 3、TypeScript、Vite、Vue Router、Pinia、Axios |
| UI 与图标 | Tailwind CSS v4、shadcn-vue、reka-ui、@lucide/vue |
| 后端 | Python、FastAPI、Uvicorn、SQLAlchemy、Alembic |
| 数据与文件 | 生产使用 PostgreSQL，本地按模块支持范围使用 SQLite，私有文件存放在受管目录 |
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

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

## 快速开始

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/quick-start-terminal.svg#still">
    <img src="docs/readme/quick-start-terminal.svg" alt="Windows PowerShell 本地启动示例。运行 npm run dev:local 后，用 npm run dev:status 核对前端、API 和文档 worker。" width="100%">
  </picture>
</p>

在已配置的 Windows 工作区根目录打开 PowerShell。首次使用请先完成下方准备步骤。图中为示例，实际状态以命令输出为准。

```powershell
npm run dev:local
npm run dev:status
```

### 01 · 准备工作区

容器构建基线为 Node.js 24、Python 3.13。本地 Python 以已有兼容环境和项目依赖为准。新工作区或依赖变更后，在仓库根目录安装前端依赖。

```powershell
npm ci
```

后端需准备兼容的 Python 虚拟环境并安装 `backend/requirements.txt` 中的依赖。配置字段参考 [backend/.env.example](backend/.env.example)，实际 `backend/.env`、数据库及私有文件目录必须使用经授权的开发环境配置，不得直接复用未经确认的生产数据库。

> [!IMPORTANT]
> 已有工作区应保留原配置。启动前完成必要的数据库备份与明确迁移；不要为启动而重置数据库、覆盖配置或未经确认运行迁移。缺少已配置的数据库文件时，本地启动器会拒绝创建空库。

### 02 · 一键启动（Windows 推荐）

运行上方的 `npm run dev:local` 后，用 `npm run dev:status` 核对各项服务。

| 服务 | 本地入口 |
| :--- | :--- |
| Vue 主站 | [http://127.0.0.1:5173/](http://127.0.0.1:5173/) |
| FastAPI | [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) |
| 文档处理 worker | 通过 `npm run dev:status` 检查 |

启动器读取当前工作区的 `backend/.env`，保留已配置数据库、私有文件目录与功能开关，不执行迁移、重置或 Git 拉取。前端、API 和 worker 全部健康才报告就绪。启用在线文档时还会检查该服务。重复运行会复用已在线实例。后台日志和进程身份保存在 Git 忽略的 `.local-dev/`，允许当前工作区存在未提交修改。

以下命令会停止由启动器管理且身份仍一致的进程及其子进程。

```powershell
npm run dev:stop
```

启动前已运行的服务不会被接管或停止。停止运行中的 worker 会中断当前处理。原件和任务仍保留，之后按既有租约与重试规则恢复。

<details>
<summary><strong>手动分终端启动 / 指定 Python 环境</strong></summary>

在第一个终端启动 Vite。`npm run dev:web` 也可启动同一前端。

```powershell
npm run dev
```

若当前工作区使用 `backend/.venv`，在第二个终端独立启动 API。

```powershell
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

手动启动前端与 API 不等于启动独立文档 worker；涉及文档任务时优先使用一键入口。

启动器优先使用本工作区 `backend/.venv312` 或 `.venv`，河源多工作区环境也可复用同级 `Royal-Regent-Nexus/backend/.venv312`。需要指定其他 Python 时，使用以下命令。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/local-dev.ps1 -Python 'C:\path to venv\Scripts\python.exe'
```

`scripts/start-latest-main-dev.ps1` 保留最新 main、工作区与端口检查，通过后调用同一启动入口。

</details>

### 03 · 构建与预览

完整构建还依赖图片翻译与大陆发票子工程。首次构建先分别安装依赖。

```powershell
npm ci --prefix shinobu-web
npm ci --prefix services/mainland-invoice
npm run build
npm run preview
```

根构建会先校验助手帮助注册和 Tailwind 扫描边界，再完成 Vue 类型检查、Vite 构建及两个子工程构建。独立服务的运行配置、模型安装和生产发布不由前端预览替代。

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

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

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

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

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/section-divider.svg#still">
    <img src="docs/readme/section-divider.svg" alt="" width="100%">
  </picture>
</p>

## 安全与维护

本仓库用于内部业务开发与维护。不得将真实客户数据、生产单据、凭证、密钥、设备网络地址、数据库备份或未经脱敏的截图加入 README 展示素材。所有授权、现场操作及发布以实际环境和批准范围为准。

本页的封面、技术栈、架构图、启动示例、分隔线和页脚均为 [docs/readme/](docs/readme/) 中的独立 SVG。所有图形和动画均随仓库保存，使用系统字体，无须外部图片、字体或徽章服务。启用「减少动态效果」时，页面可通过同一文件的 `#still` 片段显示静态构图。光点与状态灯仅作示意。

封面沿用[集团双 R 原标识](public/brand/huadeng_group_dynamic_logo.svg)的矢量轮廓。原 PNG 仍保留，应用内品牌资源不变。

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/nexus-footer.svg#still">
    <img src="docs/readme/nexus-footer.svg" alt="Royal Regent Nexus · 一体化工作空间 · 可追溯业务流程 · 持续演进的企业数字化平台" width="100%">
  </picture>
</p>
