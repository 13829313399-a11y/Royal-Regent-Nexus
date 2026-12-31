# 生产与质量

[业务地图](../../PROJECT_MEMORY.md) · 排产、机会试算、报工、实物交收和质量放行分别保留来源、版本、权限与责任人。上线状态查对应环境及回执。

## 六厂 QA 工程测试

华兴、华康 A/B/C/D 和华登 QA 部的[工程测试工作台](../../src/features/qa-engineering-tests/EngineeringTestWorkspace.vue)默认进入「各部门申请表」。申请单抬头按当前厂区显示，记录按本机浏览器、厂区和账号区分。工作台沿用本机浏览器中的测试单和桌面「EP测试报告」中的工作簿索引。在本机 Windows 开发服务上，待测试、测试中的已登记工作簿点「查看」可在 WPS 续填保存。已停用、待审核和已归档的工作簿使用只读预览。模板、阶段转换和保存位置见[工作台约定](../frontend/exceptions/qa-engineering-tests.md)。

<a id="molding"></a>
## 啤办与胶料

[承接厂、结算和报告追补](../business/molding-sample-business-flow.md#承接厂结算和报告追补)区分工程来源厂与执行厂，月报按业务开单日期。啤办接口为 `/api/injection`。
[页面](../../src/views/MoldingSampleView.vue) → [API](../../backend/app/api/molding_sample.py)、[业务服务](../../backend/app/services/molding_sample.py)、[Schema](../../backend/app/schemas/molding_sample.py)、[Model](../../backend/app/models/molding_sample.py)、[初始迁移](../../backend/alembic/versions/20260701_0001_create_molding_sample_schema.py)。[API 回归](../../backend/tests/test_molding_sample_api.py)核对权限与实际结算依据。

<a id="cutting"></a>
## 华康 C 裁床

主站使用金蝶 BOM 分款核对、逐行编辑和发布。关联后在物料库存按订单申请或批量汇总，签收人取登录账号。排期时核算已签收净量并选择执行方。历史任务可追溯。

[岗位跳转、发布与退耗](../business/huakang-c-cutting-module-plan.md#发布依据岗位跳转与退耗核对)规定 BOM 执行版本、原实发与退料额度、失败后的读取/焦点和分页统计。[验收样本边界](../business/huakang-c-cutting-independent-acceptance.md#独立验收样本的可见范围)用于独立验收版，P2b 原岗位签认件仍待现场确认。
[裁床壳](../../src/features/cutting-operations/CuttingWorkspaceShell.vue) → [API](../../backend/app/api/cutting_operations.py)、[工作台服务](../../backend/app/services/cutting_workspace.py)、[authorize](../../backend/app/services/cutting_ops.py)、[Schema](../../backend/app/services/cutting_schemas.py)、[物料耗用迁移](../../backend/alembic/versions/20261014_0156_cutting_material_usage.py)、[生产模型](../../backend/app/models/cutting_ops.py)与[物料耗用](../../backend/app/models/cutting_material_usage.py)。[定向回归](../../backend/tests/test_cutting_materials.py)结合[布料仓收发](warehouse.md#fabric)核对同厂申请、实发、签收和更正。
工作台按日报和排期的写权限分别显示办理入口。无对应写权限时显示「查看日报」或「查看排期」，保留任务业务日并优先定位原日报。从「核定执行条件」或「查看排期」进入订单排期时，按[订单定位回归](../../src/features/cutting-operations/__tests__/contextRecovery.spec.ts)核对任务业务日、订单标题和读取期间的主动移焦。

<a id="injection"></a>
## 注塑排产中枢

华兴、华登、华康 A/B 共用[排期工作台](../../src/views/InjectionSchedulingView.vue)。[排产合同](../business/injection-center-contract.md)说明排单、手写登记与报产、现场发布、实物模具流转和 Excel 往返。服务通过 `/api/injection-center/{factory}` 按厂隔离。[本地常规启动](../business/injection-center-contract.md#本地常规启动)可沿用主站登录和已有排产库，也可单独在本地空库试跑。啤办与客户订单收件保持独立。

[早期排程退役迁移](../../backend/alembic/versions/20261116_inj_retire_scheduling.py)与后续排产试点属于不同历史版本。回放已发布的迁移仍会创建试点表和权限记录。旧权限仅供追溯。重建使用[六张独立表](../../backend/alembic/versions/20261229_injection_center.py)。PostgreSQL 按本厂生产部 `injection_center:manage` 授权，保留现有系统管理员授权和显式禁止。[正式启用与回退](../business/injection-center-contract.md#正式启用与回退)与[授权及并发验证](../../backend/tests/test_injection_center_production.py)单独核对。参见[启动隔离回归](../../backend/tests/test_retired_injection_checkout.py)。

<a id="three-d"></a>
## 华康 A 3D 打印

[设备、网络与操作合同](../three-d-printing-deployment.md)区分云端观察、现场采集与实际设备控制。注册身份与日期跟随原记录，历史机号、附件版本与导入墓碑保留。远程暂停/继续与长期无人值守分别需要现场证据。
[工作区](../../src/views/ThreeDPrintingManagementView.vue) · [注册与读取 API](../../backend/app/api/three_d_printing.py) · [按厂授权](../../backend/app/services/three_d_printing.py) · [现场服务](../../backend/app/services/three_d_live.py) · [Schema](../../backend/app/schemas/three_d_printing.py) · [Model](../../backend/app/models/three_d_printing.py) · [遥测留存迁移](../../backend/alembic/versions/20261116_0195_three_d_telemetry_retention.py) · [API 回归](../../backend/tests/test_three_d_printing_api.py)。连接器及现场代理见[子工程地图](../agent-routing/repo-map.md)。

<a id="qc"></a>
## QC 验货、移动与审核

先看[工作区、代理和现场边界](../business/qc-department-integration.md#qc-工作区与发布约定)。[反审与分级删权](../business/qc-department-integration.md#登录厂区与权限)、[待审更正与读回执](../business/qc-complete-business-process.md#待审更正读回执照片和分级删除)、[报告补录与照片冻结](../business/qc-complete-records.md#本厂工作簿补录报告区间和冻结证据)分别说明权限、操作与证据版本。业务订单事实保留在业务部。
[验货页](../../src/views/QcOperationsCenterView.vue) → [部门代理](../../backend/app/api/qc_department.py)、[移动配对](../../backend/app/api/qc_mobile.py)、[验货与报告](../../backend/app/services/qc_workflow.py)。[Schema](../../backend/app/schemas/qc_inspection.py) · [Model](../../backend/app/models/qc_inspection.py) · [资料发件箱迁移](../../backend/alembic/versions/20261110_0194_qc_dossier_outbox.py) · [流程测试](../../backend/tests/test_qc_workflow.py) · [模板清单测试](../../backend/tests/test_qc_weekly_template_manifest.py) · [移动回归](../../backend/tests/test_qc_mobile.py)及[发布探测](../../backend/tests/test_qc_mobile_release_check.py)。
验货台「新增验货」的表头识别和上海业务日范围见[排期导入约定](../business/qc-department-integration.md#当前交付)。[供应商质量管理](supplier-quality.md)与 QC 平级，使用独立的来料登记与厂区归档。

<a id="spray"></a>
## 喷油生产

[业务 API](../spray-production/API_CONTRACT.md)与[公式目录](../spray-production/FORMULA_CATALOG.md)管理真实物料批次、工艺版本、产能、确认报工、交接及独立工资。导入保留原件、行列和来源。
[路由](../../src/features/spray-production/routes.ts) · [API](../../backend/app/api/spray_operations.py) · [服务与鉴权](../../backend/app/services/spray_ops/authz.py) · [Schema](../../backend/app/services/spray_ops/schemas.py) · [Model](../../backend/app/models/spray_ops.py) · [迁移](../../backend/alembic/versions/20260922_0119_spray_ops.py) · [业务回归](../../backend/tests/test_spray_ops.py)。

<a id="uv"></a>
## 华康 A UV 打印

[UV API 与操作合同](../uv-operations/API_CONTRACT.md)管理机台、夹具、子批、开完工、更正链与结算。`UV_OPS_ENABLED` 与本厂实际授权分别检查，模拟值、现场 PrintMon 采样和设备控制分别取证。
[路由](../../src/features/uv-operations/routes.ts) · [API](../../backend/app/api/uv_operations.py) · [服务与授权](../../backend/app/services/uv_operations/authz.py) · [Schema](../../backend/app/schemas/uv_operations.py) · [Model](../../backend/app/models/uv_operations.py) · [迁移](../../backend/alembic/versions/20260923_0121_uv_ops.py) · [业务回归](../../backend/tests/test_uv_ops.py)。
