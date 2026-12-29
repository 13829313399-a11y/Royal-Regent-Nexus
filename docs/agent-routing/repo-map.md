# 仓库地图与定向验证

[业务导航](../../PROJECT_MEMORY.md)按岗位任务找合同与测试。以下命令在所列包目录运行。技术地图记录已配置的入口，各次交付另行报告实际运行结果。

## 主站与后端

| 位置 | 注册入口 | 常用验证 |
| --- | --- | --- |
| 仓库根，Vue / TypeScript | [路由](../../src/router/index.ts)、[页面准入](../../src/config/pageAccessPolicy.ts)、[AppShell](../../src/components/layout/AppShell.vue)、[样式变量](../../src/style.css) | `npm run test:unit -- <spec 路径>`、`npm run typecheck:app`、`npm run typecheck:test` |
| [根包](../../package.json) | `npm run build` 校验 Tailwind 扫描范围，执行 Vue 类型检查、Vite 构建及图片翻译、大陆发票子工程构建 | 任一构建步骤失败时停止 |
| [backend](../../backend) | [FastAPI 注册](../../backend/app/main.py)、[服务](../../backend/app/services)、[Schema](../../backend/app/schemas)、[模型](../../backend/app/models)、[迁移](../../backend/alembic/versions) | 在项目 Python 环境从 backend 执行 `python -m pytest tests/<文件>`。只读检查迁移端点用 `python -m alembic -c alembic.ini heads` |
| 治理 CLI | [任务证据与交接](task-lifecycle.md) | `npm run check:agent-docs`（只读自检，独立于构建）、`npm run test:task-lifecycle`、`npm run test:agent-docs` |

后端按 Asia/Shanghai 解释业务日期，API 从 /api 注册，健康检查为 /health。本地数据库按模块支持范围选择，生产使用 PostgreSQL。六厂区 ID 见后端 [ALLOWED_FACTORY_IDS](../../backend/app/services/auth.py) 和前端 [productionFactoryContextIds](../../src/data/enterpriseMock.ts)。`group` 是集团上下文。具体业务操作由服务端按厂区及任职授权。啤办使用 `/api/injection`，[注塑排产中枢](../project-memory/production.md#injection)使用 `/api/injection-center/{factory}`，见[正式启用](../business/injection-center-contract.md#正式启用与回退)、[本地常规启动](../business/injection-center-contract.md#本地常规启动)和[隔离试跑](../business/injection-center-contract.md#隔离启动与验证)。

## 服务、边缘程序与独立工具

| 工作目录 | 范围与直接入口 | 已配置的验证方式 |
| --- | --- | --- |
| [services/qc-department](../../services/qc-department/README.md) | QC 嵌入端与 Node 服务，接手前读[工作区约定](../business/qc-department-integration.md#qc-工作区与发布约定) | `node --test nexus-integration.test.js`，开发入口 `npm run dev` |
| [services/indonesia-shipping](../../services/indonesia-shipping/README.md) | .NET 解决方案和独立 [web 包](../../services/indonesia-shipping/web/package.json) | 服务目录 `dotnet test IndoShipping.sln`，web 内 `npm test`、`npm run typecheck`、`npm run build` |
| [services/mainland-invoice](../../services/mainland-invoice/package.json) | 主站集成大陆发票 | `npm test`、`npm run build` |
| [services/three-d-printer-connector](../../services/three-d-printer-connector/package.json) | 打印设备连接服务 | `npm test`、`npm run check`、`npm run typecheck` |
| [edge/three-d-printing-agent](../../edge/three-d-printing-agent/package.json) | 现场 Node 代理 | `npm run check` |
| [edge/uv-printing-agent](../../edge/uv-printing-agent/pyproject.toml) | Python UV 采集代理 | 测试环境 `python -m pytest`，入口 `rr-uv-agent` |
| [shinobu-web](../../shinobu-web/README_FOR_RR.md) | 图片翻译 Web 集成，扩展单独构建 | `npm run build:rr`、`npm run check:web-regression`、`npm run typecheck` |
| [tools/customer-order-trial](../../tools/customer-order-trial) 和 [tools/huakang-b-jp-trial](../../tools/huakang-b-jp-trial) | 各自独立的试用 API 和 web 包 | 在 factory-trial-delivery 运行 [`python check_backends.py`](../../tools/factory-trial-delivery/check_backends.py) 准备隔离后端、分进程验证；各自 web 下 `npm test`、`npm run typecheck:test`、`npm run build` |
| [tools/factory-trial-delivery](../../tools/factory-trial-delivery/README.md) | 试用交付打包、启动与兼容验证 | `python -m pytest tests`，交付物检查见 [verify_delivery.py](../../tools/factory-trial-delivery/verify_delivery.py) |
| [tools/mainland-invoice-offline](../../tools/mainland-invoice-offline/package.json) | 离线发票工具 | `npm test`、`npm run check:assets`、`npm run build:offline` |
| [tools/Tesseract-OCR](../../tools/Tesseract-OCR) | OCR 语言资源 | 随调用方的识别流程验证 |

Windows 的 `npm run dev:local` 会复用健康的前端、API 和文档 worker。切换工作区、依赖或后端代码后，若仍在复用旧进程，先 `npm run dev:stop`，再 `npm run dev:local`。用 `npm run dev:status` 分别核验前端、API 和文档 worker。worker 的运行状态由本机近期心跳与 `app.workers.document_tools` 进程共同确认，健康状态本身不能证明已加载新代码。[本地启动脚本](../../scripts/local-dev.ps1)发布依据见[部署与恢复](../aliyun-docker-deploy.md)。
