# QC_department 接入 Nexus

## 当前交付

验货台「新增验货」按旧 XLS 或验货台 XLSX 的排期表头识别工作表，文件名及标签名不限。按上海业务日，只预览并追加结束日期为当天或以后的记录，跨天仍在进行的记录保留原起止日期。未提交的预览跨日须重新核对；已提交的同一确认请求可跨日重试，不重复追加。

原 `/modules/qc/inspection-operations` 页面已替换成 QC_department 宿主，点击 QC 部入口直接显示嵌入工作台。检验、审核、统计、PDF 和表格导出沿用独立系统；上方保留返回 QC 模块中心按钮。旧子路由继续进入这个宿主，不把旧 Nexus 记录 ID 对应到新系统记录。

指定 Mac 上的 QC 开发沿用[固定工作区和分支](#qc-工作区与发布约定)，源码位于仓库内的 `services/qc-department`。不得将父目录或旧副本当作开发仓库，也不为每次发布创建克隆或工作区。保留旧目录的私有运行数据，数据库和运行服务的迁移状态需单独核实。原 Nexus 的 QC 表、接口和历史附件保留，没有删库，也没有把两套记录混合。

## 业务部代码定位

| 层级 | 入口 |
| --- | --- |
| 业务部页面 | `src/views/CustomerOrderCenterView.vue` 的 `customer-schedule` / 各客排期 |
| 前端接口 | `src/api/customerOrderSchedule.ts` |
| 后端路由 | `backend/app/api/customer_order_ledger.py` 的 `schedule_customers`、`customer_schedule` |
| 查询与分组 | `backend/app/services/customer_order_schedule.py` 的 `read_schedule` |
| 数据源 API | `GET /api/customer-order-ledger/schedule/customers` 与 `GET /api/customer-order-ledger/schedule` |

业务接口按厂区、客户读取，包含未走货、已走货、取消及验货分组，并使用其原有业务权限。此次没有改动业务部接口或数据。

## 正式排期与验货任务

`GET api/schedule-source` 现在返回 `contract_version=2`、`status=ready`、`mapping_version=qc-task-v1`、`source_available=true`、`import_enabled=false`。数据来自当前厂区正式订单台账，空列表表示没有已保存的订单；不把示例导入为正式数据。只读映射客户、业务参考号、客PO、货号、名称、数量、包装和明确的验货日期；走货日期不代替验货日期，未知字段留空并在推送前确认。

客排期保留原 14 列、组合筛选、行高和列宽。新增复选及确认推送：逐行确认行验/客验、计划日期、数量和批次；重复请求不重复建任务，同单分批/重验使用不同批次。正式排期的完成情况由关联任务生成，点击可查看全部相关验货。

验货明细新增待验、草稿、待审核、退回、已审核任务工作区；旧记录和原功能保存在可展开历史区。QC 保存草稿后明确确认提交，服务端锁定记录及附件。主管在审核中心查看完整信息并通过或退回，退回后可修改重提；通过不改变检验判定。流程与权限见[验货运营中心业务需求](QC验货运营中心业务需求.md)，存储、旧记录与审核行为见[运行契约](qc-legacy-runtime-contract.md)和[完整资料存档](qc-complete-records.md)。

客排期的 Excel 导出及专用下载接口已移除。

### 验货台打印

验货台打印预览、PDF 和 Excel 共用项目内的 qc-schedule/inspection-desk.xlsx。所选记录按计划验货日期排列，跨日排期显示日期范围。PDF 转换使用 LibreOffice Calc 和 CJK 字体。

导出沿用单表、分组表头、验货日期下拉筛选和横向打印。18 列依次为验货日期、客户、PO#、出口国、货号、产品名称、数量、装箱、箱数、生产、机构、客PO#、验货结果、抽查数量、验货问题、备注、照片、检验人员。验货结果取页面保存的判定，照片按记录嵌入。

导入时只计有效记录，空白备用行的标准箱数公式不计入。XLSX 的 Q 列可以使用浮动照片、WPS 或 Excel 单元格内嵌图片。照片必须能对应到一条记录；找不到图片或无法确定所属行时，预览提示调整，整批不写入。旧 XLS 模板没有照片列，包含照片时需改用 XLSX 模板。导入和可编辑验货记录把 REJ 识别为 FAIL，保留来源原值及既有审核快照；COND、HOLD 不作自动转换。

待审核展开的完整工作簿中，已明确为行验的记录不为「改善措施」空格填绿，客验仍提示绿色；两者都允许有本厂填写权限的人直接编辑、清空和保存，提交及确认条件不变。

验货台导入 XLS/XLSX 时，「机构」中的英文名称（例如 Goliath）按客验分组、筛选，机构列及排期导出仍保留导入名称。空白和 N/A 等占位值可在汇总中按「待确认」查找。已有模板记录无须重新导入；升级前已确认的记录可直接用于日报、周报，无须先打开汇总或改写审核快照。

打印和导出均按当前厂区、导出权限、所选记录及保存版本核对。每次最多选 500 条，打印预览最多 60 页。预览与打印使用同一份 PDF，变更选择后需重新生成预览。

## 登录、厂区与权限

- 所有嵌入资源和 API 都经过 Nexus 的 `rr_session` 和 QC 厂区权限校验。嵌入 URL 绑定当前用户和授权版本，旧账号页面不能利用新账号 Cookie 提交。
- 明确映射六个 Nexus 厂区至 QC 的 `hy-*` 子公司库；集团和未知厂区不会回落到东莞或华兴。
- Node 服务仅信任共享网关令牌，生产没有宿主机端口。浏览器不能调用独立登录、SSO 或账号管理 API，也拿不到原账号密码摘要。
- 新任务审批使用独立 `qc_inspection:review`，仅内置 QC 主管/经理拥有，检验员没有。旧 QC 整条记录同步同时要求 `qc_inspection:order_write`、`qc_inspection:result_write`。这是完整记录同步尚未拆成订单/结果接口前的保守边界。
- 电脑审核中心继续允许有本厂 `qc_inspection:result_write` 权限的质检员自审确认。按服务端北京时间，普通质检员仅可在验货日期当天或审核确认当天反审核；超期及历史已完成记录，须由具有本厂 `qc_inspection:review` 权限的人员（如 QC 主管、经理或专用账号）反审核。判定验货日期优先使用审核确认时冻结的日期；旧版未冻结时按实际验货日期、排期起始日期依次取值。
- 电脑验货台允许本厂同时具备 `qc_inspection:order_write`、`qc_inspection:result_write` 的人员删除未提交或历史退回记录，手机验货无删除入口。本厂固定 QC 主管、经理可在待审核列表删除；已审核单须先反审核。已审核直接删除、验货汇总、不良库、名单、导入清理的删除及历史批次撤回仍受独立权限 `qc_inspection:record_delete`（仅限专用账号 `QC_test` 在六厂逐厂明确绑定 `qc_record_admin`；系统管理员和普通 QC 岗位均无此权限或管理删权标签）。验货台、待审核和已审核均可按当前列表选中记录后软删除，含空白草稿和历史已完成记录；已入账记录从审核中心删除后同步撤出验货汇总和报表。删除保留后台审计快照，源自客排期的被删除任务可重新推送，业务部原始订单保持原样。已被历史记录引用的不良描述仅允许停用。客户/不良库日常新增编辑使用 `customer_manage`；导出使用 `report_export`。
- 浏览器缓存按用户/厂区隔离在 sessionStorage。初始化失败不会回退示例记录；保存失败会阻断后续写入，提示重载核对。
- 删除带历史库来源的记录时，QC 先撤出记录、保留审计，并在同一事务内保存旧源处理状态。只有绑定版本与当前 Node 原件相符时才归档；没有匹配的归档凭证且找不到原件时明确返回「历史库找不到原件」。连接失败显示「历史库归档待重试」，重试原请求或重新读取验货台、审核列表均会继续处理。没有可核验版本、版本不符及升级前没有归档凭证的删除，保留原件并记录「历史原件待核对」。留存原件按厂区和旧源生成标识隔离，刷新或通过历史修订入口均不会重新接入。已知产生于旧 QC 记录之后的同号恢复记录有独立身份，可正常显示。
- 客户、供应商、加工类型共用一个名单版本，不良描述库单独计版本。基于当前版本可以重新新增已删除的同名项，保留删除审计。过期版本提示刷新后再保存。历史验货记录缺少审核状态时按已审核处理。模板参考清理限于未修改且未进入提交锁定的参考记录。覆盖替换保留 ID 和内容均相同的审核记录。
- 云端 OCR 密钥不随源目录复制；没有配置时保留原本的本地 OCR 路径。
- `QC_RECORD_ADMIN_BOOTSTRAP_SECRET` 只用于首次创建专用账号，至少 12 位；未配置时预留停用身份。已存在的密码和状态由 IAM 维护，启动补齐缺失厂区绑定不会解除停用或重置密码。

## QC 内部数据与日期规则

来料日期与检验日期独立保存，无法确定时留空；明细、审核、导入预览及相应报告记录行标红并显示文字提示。新增、继续录入、批量、Excel/JSON 和 OCR 不再自动补今天或复制另一种日期。OCR 只有明确标记的来料/来货/收货日期才进入来料字段，普通“日期”、送货日期、检验日期不猜归属。OCR 预览中人工核对的两种日期分别应用，多货品连续录入也保留。历史原始日期不批量改写，编辑无关字段保留原值。

日报、周报及其 PDF 内容按各自既有取数范围展示记录备注和不良明细备注原文，不重新分类、计数或判定。公司抬头使用当前厂区，数量字符串按数值求和；刷新明细同步刷新供应商/客户/加工类型候选；本地 CSV 在筛选无结果时只导出表头，不回退全部记录。服务端 CSV/Excel 的审核范围未变。

用户明确暂缓：日期统计归属、通过率、导出审核范围、平均不良率、高风险规则、不良统计。现有日报双日期取数、周报按来料日期取数等差异继续存在；周图的空来料日期仍可能按旧逻辑归当前周。这些限制不能宣称已统一。此前内部一致性修复未改业务部；客排期已按单独授权更新界面框架，新任务实际验货备注随已审核只读投影进入日报周报，示例备注不参与。

## QC 工作区与发布约定

QC 在所有设备上遵循仓库统一的 [Git 与发布规则](../../AGENTS.md#安全与业务真实性)。原指定 Mac 的常设发布授权已取消。

以下工作区约定适用于指定 Mac 的 QC 工作。固定开发仓库是 `/Users/chris/Desktop/QC_test/qc-update-20261107`，固定分支是 `codex/qc-development`，本地 `main` 用于 ERP 上游同步。正式 QC 功能基线包含该分支尚未合并的有效提交及工作区修改。运行目录 `/Users/chris/Desktop/QC_test/Royal-Regent-Nexus` 只用于核对实际服务，保留其数据库、凭据和运行配置。父目录 `QC_test` 和 `/Users/chris/Desktop/Analysis__output` 均不能充当正式仓库。获准用于比较的主线工作树要记录绝对路径和起始提交。

1. **每次开始或环境发生变化后重新核对。** 包括只读调查、设计和预览。记录聊天目录，运行 `pwd`、`git rev-parse --show-toplevel`、`git branch --show-current`、`git remote -v`、`git status --short` 和 `git rev-parse HEAD`。核对 GitHub 仓库 `13829313399-a11y/Royal-Regent-Nexus`、固定分支及本机路径。目录、分支、远端或 detached HEAD 有出入时说明实际情况，保留原工作树。新建克隆或比较工作树需要明确授权。
2. **比较两侧版本。** 运行 `git fetch origin --prune` 后解析 `origin/main`。失败时标注缓存引用未经本次验证。用 `git rev-list --left-right --count HEAD...origin/main` 和双向 `git log --oneline`（`HEAD..origin/main`、`origin/main..HEAD`）检查本地独有及上游独有提交，再检查相关文件和未提交差异。用 `git worktree list --porcelain`、`git rev-parse --git-dir --git-common-dir` 分辨主检出及关联工作树。报告实际源目录与用途、分支、两端 SHA、双方差异数量、工作区状态和未解差异。预览另列源码与运行副本。非 Git 聊天目录没有起始提交。
3. **同步和冲突。** 只读或预览任务只获取和比较。正式 QC 业务开发前，先保护本地增加、修改和有意删除，再在获准范围内将最新主线集成至固定分支。重查状态、祖先关系和相关验证。遇到可能损失已有工作或需要业务取舍的冲突，报告具体问题再处理。保留现有分支、远端和工作区，禁止强推或用清空工作树的方式消除差异。
4. **发布检查。** 获准发布时，运行完整 QC 测试套件和应用构建，修复失败并复查，核对删除项和最终差异。按授权范围执行 Git 操作，合并前须满足仓库检查。合并后核对远端结果，在授权范围内同步本地 `main` 与固定 QC 分支。Squash 后先保护未发布工作再理顺分支。固定分支继续保留，其他旧 QC 分支只在明确批准、已合并、无未完成 PR 和独有有效工作时删除。
5. **保护工作区与数据。** 版本核查本身不授权合并、部署、迁移、重启或删除目录。保护其他部门改动、私有业务数据及凭据，将虚拟环境（含 `backend/.venv` 符号链接）留在 Git 之外。

## 本地运行

Mac 上的固定开发目录为 `/Users/chris/Desktop/QC_test/qc-update-20261107`。使用旧启动快捷方式时，先核对它指向的目录。配置好私有环境和数据库路径后，在仓库根目录运行 `npm run dev` 或 `npm run dev:web` 启动前端（`http://127.0.0.1:5173/`），在另一个终端运行 Uvicorn 启动 API（端口 8000）。需要联调私有 QC 服务（端口 3411）时，按下文配置后端。Windows 的分终端启动命令见 [README 的“快速开始”](../../README.md#快速开始)，展开“手动分终端启动 / 指定 Python 环境”即可查看。

`backend/.env` 保留原主系统数据库和文件存储设置，启用 `QC_DEPARTMENT_MANAGED=true`。主 API 的 lifespan 自动启动私有 QC，等待受令牌保护的就绪响应；正常退出、启动异常或父进程消失均回收自己启动的 QC。占用端口时报错，不接管或结束未知服务。直接重启原有 uvicorn 后端也会启动最新 QC，不需要独立运行 QC_department。

QC 的固定持久目录由 `QC_DEPARTMENT_DATA_DIR` 指定，本机为主项目 `backend/data/qc-department/companies`。已确认的 QC 数据只在合并时迁入，启动脚本不复制、不重置任何数据库。网关令牌保存于其上一级私有文件，日志也在上一级。主系统继续使用原 `.local-dev/preview/preview.sqlite3`，未用旧 5174 的主库快照覆盖。旧 5174/8011 预览和 3401 独立 QC 不再运行。

生产 Compose 显式设置 `QC_DEPARTMENT_MANAGED=false`，继续由 Compose 管理私有服务。

## 生产包装与数据边界

`docker-compose.prod.yml` 已增加私有 `qc-department` 服务及 `qc-department-data` 持久卷，API 镜像打包前端资源。部署环境必须配置至少 32 字符随机 `QC_DEPARTMENT_GATEWAY_TOKEN`，API 与 Node 使用同一值。令牌不得提交到源码。Node 24 支持内置 SQLite，无需安装 npm 业务依赖。

新持久卷不会自动带入已有 QC 数据；本次没有操作生产服务器。生产上线前应通过一致性备份明确迁入哪些公司库，校验各库记录数并设置卷属主。不得把示例数据当成历史迁移，不删除原 Nexus QC 表。完整 Docker 构建、卷迁移及生产域名验收尚未执行。

## 验证边界

针对性测试覆盖真实 Nexus 会话、权限、跨厂拒绝、账号切换、静态路径保护、未映射排期、真实 Node 保存/读取/CSV 导出、PDF 导出权限、空库编号与前端宿主切换。合并时源副本经过一致性校验；后续 QC 内部修复以当前打包目录为准。

当前环境缺少 Chrome DevTools MCP，未执行完整浏览器布局/OCR/PDF 视觉验收。按用户要求，通过内置浏览器沿用现有 Nexus 登录并打开了华兴模块中心和 QC 工作台；这一打开操作发现的用户徽章 `esc` 未定义错误已改为现有 `_esc` 并加入登录初始化回归测试。该操作确认页面能显示，不代表全部业务流程验收。完整 `npm run build` 的 Vue 主应用类型检查和 Vite 构建通过，但最后的独立图片翻译构建因 shinobu-web 缺少依赖而失败。原 QC 安全测试中的一条移动端 textarea 字体断言在原目录也失败，属于已有问题；此次未修改该样式。

## 主要改动文件

- `src/views/QcOperationsCenterView.vue`：替换原页面内容，保留入口路由，处理连接失败和身份/厂区变化。
- `backend/app/api/qc_department.py`：登录/权限/厂区网关、嵌入上下文、正式排期和验货任务接口。
- `backend/app/main.py`、`backend/app/core/config.py`、`backend/.env.example`：注册网关和私有服务配置。
- `services/qc-department/`：原系统部署副本及 Nexus 适配；不包含原数据库和 AI 密钥。
- `scripts/start-system.py`、`scripts/dev-system.mjs`：统一启动 5173/8000；`backend/app/services/qc_department_runtime.py` 由 API 生命周期管理私有 QC。
- `Dockerfile.backend`、`docker-compose.prod.yml`、`.dockerignore`、`.gitignore`：部署包装与私有运行文件排除。
- `backend/tests/test_qc_department_gateway.py`、`src/views/__tests__/QcDepartmentHost.spec.ts`、`src/router/__tests__/qcInspectionRoutes.spec.ts`、副本内测试：接入回归。
- `shared/assistant-help/modules/qc-inspection.json`、`PROJECT_MEMORY.md`：使当前帮助和架构事实与新入口一致；旧合同另存说明。

## 本次验证记录

- `backend/.venv/bin/python -m pytest backend/tests/test_qc_department_gateway.py -q --disable-warnings --maxfail=1`：7 项通过，其中真实 Node 测试使用临时数据库。
- `npm run test:unit -- src/views/__tests__/QcDepartmentHost.spec.ts src/router/__tests__/qcInspectionRoutes.spec.ts src/data/__tests__/qcInspectionModule.spec.ts`：18 项通过。
- 副本 `nexus-integration.test.js`、`judgement-flow.test.js`、`server/record-sync.test.js` 与新增 `server/reference-data.test.js`：55 项通过；`server/export.test.js`：1 项通过。原版与接入版 24 项等价检查通过，覆盖 23 个图表；公司抬头差异单独归一。
- `app-safety.test.js`：16 项通过、1 项原有移动端字体断言失败；原 QC_department 同一测试也复现同样失败。
- `npm run build`：帮助指纹、Tailwind 扫描、Vue/TypeScript 及主应用 Vite 构建通过；最后 `build:image-translation` 报 shinobu-web 独立依赖未安装。
- Compose YAML 及私有端口/持久卷/健康依赖结构校验通过，未启动 Docker 生产容器。
- 实际主项目完成启动、正常停止、再次启动：5173 页面、8000 与 3411 健康检查均 HTTP 200；停止时三个端口全部释放。13 个 QC 库重启后与迁入时逐表摘要一致，主库仅在线状态表因打开页面发生正常变化。
- 生命周期和网关测试合计 10 项通过；独立审查另验证 API 管道关闭后 Node 退出。
- 原 QC 源码及数据库保留于 QC_test/历史副本-已停用-20261026。通过内置浏览器交付登录后的 5173 新工作台，截图位于 QC_test/合并备份-20261026/5173-重启后QC工作台.png；这不是完整 Chrome DevTools 视觉验收。

## 模板参考数据与清除边界

本地华兴 QC 按用户确认保留原东莞兴信库的 30 条记录（含模拟记录），仅用于功能和模板参考，不代表华兴实绩。原库及其他厂区不改动。`qc_reference_records` 独立记录来源公司、原编号、导入批次及原始行快照；不改变验货字段结构。参考数据原始回执保存在归档预览的 `outputs/qc-audit/`；主系统合并备份和逐库校验保存在 `QC_test/合并备份-20261026/`，不自动部署到生产。

数据导入页的“清除模板参考数据”先等待浏览器保存队列成功并冻结操作，再调用 `POST api/reference-data/clear`。接口同时要求 record_delete、result_write、order_write 和 customer_manage，事务内只删除仍与导入快照一致的参考行并写入删除墓碑；新记录和已修改参考行保留。失败回滚，不整库替换。其他浏览器尚未保存的草稿不在服务器保护范围内，正式清理前应完成所有编辑。

含参考数据的 JSON 备份携带来源信息，当前禁止作为普通业务数据回灌，以免丢失参考身份。PDF、页面抬头和 CSV/Excel 内容有参考标记。原“恢复示例”在空种子下会清空记录，接入版已移除入口且函数阻止执行。正式排期已提供只读适配；保留全部参考记录，清理仍需用户另行授权。排期仅确认生成待验任务，不自动成为已验货/PASS 记录。

## 私有模板与示例部署

历史客户工作簿、累计模板及客户排期示例不随公开仓库发布。现有本地业务文件保留原位，不迁移或删除。新环境需通过私有渠道单独配置 `backend/app/templates/qc-cumulative/<factory>/` 下的已验证 `manifest.json`、`initial.xlsx` 与修复所需 `original.xls`；客排期示例为私有的 `services/qc-department/fixtures/qc-schedule-example.json`。缺少配置时，相应端点明确返回不可用，正式业务排期和独立验货流程保留。依赖历史文件的验收必须在配置文件后执行，不能将缺少私有资料的检查称为通过。

## 移动入口的就绪与现场验证

本地 Mac 可通过 `QC_MOBILE_LAN_INTERFACE` 显式启用[跟随 Wi-Fi 的受限手机监听](../../backend/app/services/qc_mobile_wifi.py)，由桌面 API 管理；断网、换网和单独重启 API 后按当前私有地址恢复。切网后重新生成二维码。签发局域网 HTTP 二维码前核对地址仍属于本机、手机监听及页面资源就绪。正式环境使用电脑和手机共用的固定 HTTPS 地址（域名或具备可信 IP 证书的固定公网 IPv4），发码前核对入口、手机资源和 QC 服务；反向代理保留正式 Host，不依赖任意转发头判断来源。发码自检不能证明厂区手机网络可达，上线须从实际使用网络探测并用真机扫码。[移动入口](../../backend/app/api/qc_mobile.py) · [局域网监听](../../backend/app/qc_mobile_app.py) · [生产验收](../aliyun-docker-deploy.md#移动验货上线验收)
