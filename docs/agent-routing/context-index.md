# 主题索引

[根记忆](../../PROJECT_MEMORY.md)记录跨模块约束，[仓库地图](repo-map.md)列开发入口和命令。查一项业务时，从它的专题、实际实现和对应测试开始。表中的测试用于定位已有契约。

## 账号、门户与工作台

| 主题 | 专题依据 | 源码入口 | 定向回归 |
| --- | --- | --- | --- |
| [账号与 IAM](../project-memory/platform.md#iam) | [iam-navigation.ts](../../src/components/iam/workspace/iam-navigation.ts) | [identity.py](../../backend/app/api/identity.py) | [test_iam_api.py](../../backend/tests/test_iam_api.py) |
| [集团首页](../project-memory/platform.md#dashboard) | [DashboardView.vue](../../src/views/DashboardView.vue) | [enterpriseMock.ts](../../src/data/enterpriseMock.ts) | [dashboardVisual.spec.ts](../../src/components/dashboard/__tests__/dashboardVisual.spec.ts) |
| [部门门户](../project-memory/platform.md#portal) | [WORKFLOWS.md](../frontend/WORKFLOWS.md) | [ModuleCenterView.vue](../../src/views/ModuleCenterView.vue) | [moduleCenterFactoryScope.spec.ts](../../src/views/__tests__/moduleCenterFactoryScope.spec.ts) |
| [通知与事项工作台](../project-memory/platform.md#work-center) | [IMPLEMENTATION.md](../work-center/IMPLEMENTATION.md) | [work_center.py](../../backend/app/api/work_center.py) | [test_work_center_api.py](../../backend/tests/test_work_center_api.py) |
| [模块目录与占位页](../project-memory/platform.md#catalog) | [pageAccessPolicy.ts](../../src/config/pageAccessPolicy.ts) | [enterpriseMock.ts](../../src/data/enterpriseMock.ts) | [productionModuleEntry.spec.ts](../../src/views/__tests__/productionModuleEntry.spec.ts) |
| [曜灵助手](../project-memory/platform.md#assistant) | [RUNBOOK.md](../assistant/RUNBOOK.md) | [assistant.py](../../backend/app/api/assistant.py) | [test_assistant_api.py](../../backend/tests/test_assistant_api.py) |

## 报价、订单与发票

| 主题 | 专题依据 | 源码入口 | 定向回归 |
| --- | --- | --- | --- |
| [内部报价与客价](../project-memory/commerce.md#quotes) | [internal-quote-collaboration-design.md](../business/internal-quote-collaboration-design.md) | [internal_quote.py](../../backend/app/api/internal_quote.py) | [test_internal_quote_api.py](../../backend/tests/test_internal_quote_api.py) |
| [客户订单中心](../project-memory/commerce.md#orders) | [customer-order-center-business-process.md](../business/customer-order-center-business-process.md) | [customer_order_ledger.py](../../backend/app/api/customer_order_ledger.py) | [test_customer_order_ledger.py](../../backend/tests/test_customer_order_ledger.py) |
| [大陆发票](../project-memory/commerce.md#mainland-invoice) | [mainland-invoice-deployment.md](../business/mainland-invoice-deployment.md) | [mainland_invoice.py](../../backend/app/api/mainland_invoice.py) | [test_mainland_invoice_api.py](../../backend/tests/test_mainland_invoice_api.py) |

## 采购、库存与工程物料

| 主题 | 专题依据 | 源码入口 | 定向回归 |
| --- | --- | --- | --- |
| [纸箱采购与仓库](../project-memory/warehouse.md#carton) | [纸箱模块业务逻辑说明书.md](../business/纸箱模块业务逻辑说明书.md) | [carton_procurement.py](../../backend/app/api/carton_procurement.py) | [test_carton_procurement_api.py](../../backend/tests/test_carton_procurement_api.py) |
| [华康 C 布料仓与半成品仓](../project-memory/warehouse.md#fabric) | [warehouse-framework-reuse-plan.md](../business/warehouse-framework-reuse-plan.md) | [warehouse_operations.py](../../backend/app/api/warehouse_operations.py) | [test_warehouse_operations.py](../../backend/tests/test_warehouse_operations.py) |
| [华康 C 工程 BOM 与物料计划](../project-memory/warehouse.md#bom) | [huakang-c-engineering-bom-requirements.md](../business/huakang-c-engineering-bom-requirements.md) | [engineering_bom.py](../../backend/app/api/engineering_bom.py) | [test_engineering_bom.py](../../backend/tests/test_engineering_bom.py) |
| [船务邮箱同步](../project-memory/warehouse.md#shipping-mail) | [同步回执与重复请求](../project-memory/warehouse.md#shipping-mail) | [shipping_mail.py](../../backend/app/api/shipping_mail.py) · [shipping_mail_account_service.py](../../backend/app/services/shipping_mail_account_service.py) | [test_shipping_mail_imap.py](../../backend/tests/test_shipping_mail_imap.py) · [shippingMailSyncFeedback.spec.ts](../../src/features/shipping-management/__tests__/shippingMailSyncFeedback.spec.ts) |
| [船务出货单取整](../project-memory/warehouse.md#shipping-sheet-integers) | [明细与合计](../project-memory/warehouse.md#shipping-sheet-integers) | [shipping_loading.py](../../backend/app/services/shipping_loading.py) · [shipping_bulk_truck.py](../../backend/app/services/shipping_bulk_truck.py) | [test_shipping_loading.py](../../backend/tests/test_shipping_loading.py) · [test_shipping_bulk_truck.py](../../backend/tests/test_shipping_bulk_truck.py) |
| [船务车货单表头](../project-memory/warehouse.md#shipping-truck-heading) | [手填、导出和历史打开](../project-memory/warehouse.md#shipping-truck-heading) | [truckTableName.ts](../../src/features/shipping-management/truckTableName.ts) · [shipping_autogen.py](../../backend/app/services/shipping_autogen.py) | [shippingGeneratedDocsImport.spec.ts](../../src/features/shipping-management/__tests__/shippingGeneratedDocsImport.spec.ts) · [test_shipping_exports.py](../../backend/tests/test_shipping_exports.py) |
| [华兴 SO 排出货单 W217 车](../project-memory/warehouse.md#shipping-so-w217) | [表格切换、识别和留存](../project-memory/warehouse.md#shipping-so-w217) | [ShippingW217SheetPanel.vue](../../src/features/shipping-management/ShippingW217SheetPanel.vue) · [shipping_w217.py](../../backend/app/services/shipping_w217.py) | [test_shipping_w217.py](../../backend/tests/test_shipping_w217.py) |

## 生产与质量

| 主题 | 专题依据 | 源码入口 | 定向回归 |
| --- | --- | --- | --- |
| [啤办生产与胶料](../project-memory/production.md#molding) | [molding-sample-business-flow.md](../business/molding-sample-business-flow.md) | [molding_sample.py](../../backend/app/api/molding_sample.py) | [test_molding_sample_api.py](../../backend/tests/test_molding_sample_api.py) |
| [华康 C 裁床](../project-memory/production.md#cutting) | [huakang-c-cutting-module-plan.md](../business/huakang-c-cutting-module-plan.md) | [cutting_operations.py](../../backend/app/api/cutting_operations.py) | [test_cutting_materials.py](../../backend/tests/test_cutting_materials.py) |
| [四厂注塑排产入口](../project-memory/production.md#injection) | [重建 PRD](../injection-planning/PRD.md) · [阶段验收](../injection-planning/IMPLEMENTATION_PLAN.md) · [数据退役迁移](../../backend/alembic/versions/20261116_inj_retire_scheduling.py) | [排产工作区](../../src/views/InjectionPlanningWorkspace.vue) · [日计划接口](../../backend/app/api/injection_daily.py) | [退役边界测试](../../backend/tests/test_injection_retirement.py) |
| [华康 A 3D 打印](../project-memory/production.md#three-d) | [three-d-printing-deployment.md](../three-d-printing-deployment.md) | [three_d_printing.py](../../backend/app/api/three_d_printing.py) | [test_three_d_printing_api.py](../../backend/tests/test_three_d_printing_api.py) |
| [QC 验货与审核](../project-memory/production.md#qc) | [qc-department-integration.md](../business/qc-department-integration.md) | [qc_department.py](../../backend/app/api/qc_department.py) | [test_qc_weekly_template_manifest.py](../../backend/tests/test_qc_weekly_template_manifest.py) |
| [QC 移动验货](../project-memory/production.md#qc) | [正式 HTTPS 与上线验收](../aliyun-docker-deploy.md#移动验货上线验收) | [qc_mobile.py](../../backend/app/api/qc_mobile.py) | [配对与代理](../../backend/tests/test_qc_mobile.py) · [上线探测](../../backend/tests/test_qc_mobile_release_check.py) |
| [喷油生产](../project-memory/production.md#spray) | [API 契约](../spray-production/API_CONTRACT.md) | [spray_operations.py](../../backend/app/api/spray_operations.py) | [test_spray_ops.py](../../backend/tests/test_spray_ops.py) |
| [华康 A UV 打印](../project-memory/production.md#uv) | [API 契约](../uv-operations/API_CONTRACT.md) | [uv_operations.py](../../backend/app/api/uv_operations.py) | [test_uv_ops.py](../../backend/tests/test_uv_ops.py) |

## 公共工具与印尼业务

| 主题 | 专题依据 | 源码入口 | 定向回归 |
| --- | --- | --- | --- |
| [公共文档工具与在线文档](../project-memory/documents-and-shipping.md#shared-tools) | [README.md](../document-tools/README.md) | [document_tools.py](../../backend/app/api/document_tools.py) | [test_document_tools_jobs.py](../../backend/tests/test_document_tools_jobs.py) |
| [箱唛与印尼发票核对](../project-memory/documents-and-shipping.md#marks-invoice) | [carton_mark.py](../../backend/app/api/carton_mark.py) | [indonesia_invoice.py](../../backend/app/api/indonesia_invoice.py) | [test_carton_mark_api.py](../../backend/tests/test_carton_mark_api.py) |
| [印尼走货明细](../project-memory/documents-and-shipping.md#shipping) | [indonesia-shipping.md](../indonesia-shipping.md) | [indonesia_shipping.py](../../backend/app/api/indonesia_shipping.py) | [test_indonesia_shipping.py](../../backend/tests/test_indonesia_shipping.py) |
| [送印尼物料（已下线）](../project-memory/documents-and-shipping.md#materials-id) | [历史实现](../business/indonesia-materials-implementation.md) | [历史接口实现](../../backend/app/api/indonesia_materials.py) | [test_indonesia_materials.py](../../backend/tests/test_indonesia_materials.py) |

## 发布、配置与历史

[已有现网更新与回退](../aliyun-docker-deploy.md) · [生效迁移图](../../backend/alembic/versions) · [代理配置](../../.codex/config.toml) · [历史资料与回执](../archive/README.md) · [旧记忆逐段去向](../archive/memory/README.md)
