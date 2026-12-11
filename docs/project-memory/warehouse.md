# 采购、库存、工程物料与船务

[业务地图](../../PROJECT_MEMORY.md) · 原料主档以货号全集团共享，库存、领退料、冲销和成本归实际执行厂。仓库经理在已授权 PMC 范围内跨厂，主管、仓管按本厂；质量放行和纠错另验权限。

<a id="carton"></a>
## 纸箱采购、周排期与库存

[业务逻辑说明书](../business/纸箱模块业务逻辑说明书.md)管理排期四分类、下单依据、收料、核价与锁账。[供应商协同](../business/纸箱供应商协同使用教程.md)、[仓管作业](../business/纸箱模块使用教程.md)、[月结与对账](../business/纸箱月结与供应商对账方案.md)分别对应岗位操作与签认。旧 LEDGER 状态适配器的 `resolve_customer` 引用曾列为待核，使用该入口前核对当前实现。订单来源查[订单中心](commerce.md#orders)，资料状态查[主档方案](../business/纸箱模块-基础资料建设方案.md)。
[内部工作区](../../src/views/CartonProcurementView.vue)与[供应商门户](../../src/views/CartonSupplierView.vue)分别进[采购 API](../../backend/app/api/carton_procurement.py)。批次下单先查[厂客范围 authorize](../../backend/app/services/carton_schedule_coverage.py)、[分类 Decisions](../../backend/app/services/carton_schedule_decisions.py)；库存金额查[value_movements](../../backend/app/services/carton_inventory_valuation.py)。实收、供应商应付、退货与已锁账月份分别处理。
[Schema](../../backend/app/schemas/carton_procurement.py) · [单据/流水模型](../../backend/app/models/carton_procurement.py) · [迁移身份](../business/carton-migration-identity.md) · [周排期判定](../../backend/tests/test_carton_schedule_decisions.py) · [库存估价](../../backend/tests/test_carton_inventory_valuation.py) · [API 定向回归](../../backend/tests/test_carton_procurement_api.py)。

<a id="fabric"></a>
## 华康 C 布料仓与半成品仓

[收料与历史兼容](../business/fabric-receiving-plan.md)、[供应商退料与补回](../business/fabric-receiving-plan.md#供应商退料与补回)、[委外与半成品交接](../business/warehouse-framework-reuse-plan.md#跨岗位交接委外回仓与半成品单据)、[原单核对](../business/布料仓使用教程.md#从看板核实原单)。裁床申请、仓库实发、裁床签收分别记账。双边退料、半成品跨仓回执、工程 BOM 与真实订单配料和现场岗位试走需业务确认。
[工作区路由](../../src/features/warehouse-operations/routes.ts) → [收发 API](../../backend/app/api/warehouse_operations.py) → [库存服务](../../backend/app/services/warehouse_operations.py)。核对本厂岗位、对象与原单额度。[Schema](../../backend/app/schemas/warehouse_operations.py) · [库存模型](../../backend/app/models/warehouse_operations.py) · [采购实收迁移](../../backend/alembic/versions/20261008_0142_fabric_receiving.py) · [仓内单据迁移](../../backend/alembic/versions/20261009_0152_warehouse_operations.py) · [收发回归](../../backend/tests/test_warehouse_operations.py)。

<a id="bom"></a>
## 华康 C 工程 BOM 与物料计划

[工程需求 §6.4 与 §6.4.1](../business/huakang-c-engineering-bom-requirements.md)规定先精确计算损耗及抵扣、换算汇总后按采购单位进位。[审批与发布](../business/huakang-c-engineering-bom-approval-check.md)、[试算与正式采购](../business/huakang-c-material-plan-workflow.md)分开。采购建议仍需有依据的有效供给，金蝶胶水样本的整千克触发条件待确认。
[工程页面](../../src/features/engineering-bom/EngineeringBomView.vue) → [API](../../backend/app/api/engineering_bom.py) → [版本服务](../../backend/app/services/engineering_bom.py)、[Schema](../../backend/app/schemas/engineering_bom.py)、[Model](../../backend/app/models/engineering_bom.py)与[迁移](../../backend/alembic/versions/20261104_0190_engineering_bom.py)。[回归](../../backend/tests/test_engineering_bom.py)结合裁床实际引用的版本核对。

<a id="shipping-management"></a>
<a id="shipping-mail"></a>
<a id="shipping-desktop"></a>
<a id="shipping-sheet-integers"></a>
<a id="shipping-truck-heading"></a>
<a id="shipping-so-w217"></a>
## 船务管理

[船务单据合同](../business/shipping-management-contract.md)集中邮箱同步、桌面存档、逐行取整、体积换算、车单表头与 W217 历史下载。每张单据留存生成时的口径；编辑、导入、导出及记录批量处理均按当前厂区核验。
[工作区](../../src/features/shipping-management/ShippingManagementView.vue) → [船务 API 与请求结构](../../backend/app/api/shipping_mail.py) → [邮件同步](../../backend/app/services/shipping_mail_account_service.py)、[取整与单位](../../backend/app/services/shipping_sheet_numbers.py)、[W217 工作簿](../../backend/app/services/shipping_w217.py) → [Model](../../backend/app/models/shipping_mail.py)、[初始迁移](../../backend/alembic/versions/20261113_0195_shipping_mail.py)。
[邮箱幂等](../../backend/tests/test_shipping_mail_imap.py) · [导出与留存](../../backend/tests/test_shipping_exports.py) · [W217](../../backend/tests/test_shipping_w217.py) · [交互回归](../../src/features/shipping-management/__tests__)。
