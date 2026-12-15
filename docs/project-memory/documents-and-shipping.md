# 公共工具与印尼业务

[业务地图](../../PROJECT_MEMORY.md) · 公共文件处理、多人文档、船务制单和印尼走货各有独立的身份与存储边界。PMC 船务走[仓储与船务专题](warehouse.md#shipping-management)。

<a id="shared-tools"></a>
## 公共文档工具与在线编辑

[公共工具合同](../document-tools/README.md)与[工作台](../../src/views/ToolCenterView.vue)对应 `/tools`。长任务的[API](../../backend/app/api/document_tools.py)返回 202，由[独立 worker](../../backend/app/workers/document_tools.py)执行，原件、结果、修订及下载均关联所有者。[Schema](../../backend/app/schemas/document_tools.py) · [Model](../../backend/app/models/document_tools.py) · [迁移](../../backend/alembic/versions/20260908_0103_document_tool_jobs.py) · [任务回归](../../backend/tests/test_document_tools_jobs.py)。华兴 PDF 改名查[客户规则](../business/pdf-rename-buzzbee.md)，图片翻译查[子工程约定](../../shinobu-web/README_FOR_RR.md)。
[在线文档](../document-tools/online-documents.md)用同源编辑器和显式保存；文件夹归类与收件人共享分别鉴权。[页面](../../src/views/OnlineDocumentsView.vue) · [API](../../backend/app/api/online_documents.py) · [服务](../../backend/app/services/online_documents.py) · [Model](../../backend/app/models/online_documents.py) · [迁移](../../backend/alembic/versions/20261026_0177_online_documents.py) · [共享目标与授权回归](../../backend/tests/test_online_document_targeted_sharing.py)。[旧协同填表退役与数据留存](../business/collaborative-sheets.md)不产生编辑新文档的权限。

<a id="spreadsheet-merge"></a>
## 表格合并

[预览与导出合同](../frontend/spreadsheet-merge-ui-brief.md)对应 `/tools?tool=spreadsheet-merge`。[页面](../../src/features/spreadsheet-merge/SpreadsheetMergeWorkspace.vue) → [API / warehouse_templates_allowed](../../backend/app/api/spreadsheet_merge.py) → [结构](../../backend/app/schemas/spreadsheet_merge.py)、[转换服务](../../backend/app/services/spreadsheet_merge.py)。请求内解析，自带文件合并无业务表或迁移。仓库模板与专用 profile 另验同厂纸箱读取及库存写权，启用开关单独检查。
[模板授权](../../backend/tests/test_spreadsheet_merge_permissions.py) · [合并与冲突](../../backend/tests/test_spreadsheet_merge.py) · [前端流程](../../src/features/spreadsheet-merge/__tests__/SpreadsheetMergeWorkspace.spec.ts)。

<a id="marks-invoice"></a>
## 箱唛与印尼发票核对

箱唛库保留客户原件、工作表范围、文件指纹、版本和放行身份。把订单或排期与模板关联之前要按授权核对客户及明确的业务来源。供应商、仓库、QC 和客户可见的资料依各自范围。东康制版使用通用原稿读稿、Excel 原样导出或按订单保存的通用客户模板。读稿连接独立于历史制版素材；已有专版生成记录和对应原件继续按原权限查阅。

箱唛的[订单与资料合同](../business/纸箱模块业务逻辑说明书.md)、[资料工作区](../../src/views/CartonMarkWorkspaceView.vue)、[核验 API](../../backend/app/api/carton_mark.py)、[模板模型](../../backend/app/models/carton_mark.py)、[QC 证据迁移](../../backend/alembic/versions/20261010_0153_carton_mark_qc_evidence.py)及[回归](../../backend/tests/test_carton_mark_api.py)用于核对厂区、客户、资料权限、原件指纹、工作表、精确版本及放行身份。供应商提交与内部 QC 放行分别验证。
印尼发票是独立文件工具，只处理约定版式的 Faith Jet 与 RRI 原单。[页面](../../src/views/IndonesiaInvoiceReconciliationView.vue)、[API](../../backend/app/api/indonesia_invoice.py)、[Schema](../../backend/app/schemas/indonesia_invoice.py)、[处理服务](../../backend/app/services/indonesia_invoice.py)、[文件回归](../../backend/tests/test_indonesia_invoice_service.py)。

<a id="shipping"></a>
## 印尼走货明细

[合同与分厂数据](../indonesia-shipping.md#客户承接厂复期与空表)管理排期启用客户、生产承接厂、复期并发、空白模板中的公式与原件限制。开单归属与承接生产分别管理。
[主站嵌入](../../src/views/IndonesiaShippingView.vue) → [按厂网关](../../backend/app/api/indonesia_shipping.py) → [独立服务、持久化与迁移](../../services/indonesia-shipping)和[Web](../../services/indonesia-shipping/web)。[主站边界回归](../../backend/tests/test_indonesia_shipping.py)与[Web 回归](../../services/indonesia-shipping/web/tests)分开运行。

<a id="materials-id"></a>
## 送印尼物料（已下线）

[退役合同](../business/indonesia-materials-implementation.md)保留历史授权、原件、审计与浏览器草稿。旧页面回到业务部并保留有效厂区，旧 API 未注册，历史数据不自动转入印尼走货。[退役回归](../../backend/tests/test_indonesia_materials.py)。
