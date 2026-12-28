# 报价、订单与发票

[业务地图](../../PROJECT_MEMORY.md) · 跨域关系依次是业务确认订单、下游按已发布版本展开需求、各执行厂按实物记账。

<a id="quotes"></a>
## 内部报价与客价

[报价合同](../business/internal-quote-collaboration-design.md#客户报价换算与源表版本)承接华兴 BuzzBee、彩星、EDU、银辉的单位、冻结汇率、主副机与受控输出。多款分工、模板与教程见[同一合同的导入章节](../business/internal-quote-collaboration-design.md#部门参与导入预览与教程合同)。华康 A 的 360 正式路线和[华兴 360 映射](../business/huaxing-360-customer-mapping.md)分开。客表只取批准版本及客户字段白名单。
从[内部报价台](../../src/views/InternalQuoteDeskView.vue)或[客价转换页](../../src/views/CustomerPriceConversionView.vue)到[接口](../../backend/app/api/internal_quote.py)、[报价服务](../../backend/app/services/internal_quote.py)、[请求结构](../../backend/app/schemas/internal_quote.py)、[版本模型](../../backend/app/models/internal_quote.py)及[流程迁移](../../backend/alembic/versions/20260715_0016_create_internal_quote_workflow.py)。核对本厂业务审核权、乐观锁及冻结版本。
[API 回归](../../backend/tests/test_internal_quote_api.py)验证操作边界，客户单位、取整与模板展开从[按客户转换器](../../src/lib/customerPriceConverters)及[客户转换回归](../../src/lib/__tests__)定位。

<a id="orders"></a>
## 客户订单中心

华康 C 启用裁床业务后，ZURU、JAKKS 原生 PO 须搭配排期表。原四客户导入规则不变，符合下发条件的订单可从台账批量下发裁床。

[业务流程](../business/customer-order-center-business-process.md#预览可读排期台账和仓库交接)分别规定预览、另存排期、台账确认和仓库同步。[分厂映射与去重](../business/pilot-customer-po-template-mapping-rules.md#分厂客户排期与重传规则)、[价格与币种](../business/customer-order-price-and-production-variant-requirements.md#参照价合同与原币匹配)、[JP 问单](../business/huakang-b-jp-intake.md)、[ZURU](../business/zuru-unified-intake.md)按客户取用。原件、前导零、版本与历史走货保留；首批历史切换、期初数量、特殊交退货、印尼排期及仓库自动回传规则仍待业务负责人确认。
从[客户订单页](../../src/views/CustomerOrderCenterView.vue)到[台账 API](../../backend/app/api/customer_order_ledger.py)、[import_preview 与台账保存](../../backend/app/services/customer_order_ledger.py)、[Schema](../../backend/app/schemas/customer_order_ledger.py)、[Model](../../backend/app/models/customer_order_ledger.py)。查[台账迁移](../../backend/alembic/versions/20260914_0112_customer_order_ledger.py)、[单价迁移](../../backend/alembic/versions/20261208_customer_po_prices.py)与[单价接口](../../backend/app/api/customer_order_prices.py)核对厂区和系统客户归属。
[已保存来源重放](../../backend/tests/test_customer_order_ledger_save.py)中的 `test_pending_po_only_row_dedupes_against_its_own_source` 与[台账回归](../../backend/tests/test_customer_order_ledger.py)覆盖身份去重。跨部门字段看[下游接口合同](../business/customer-order-center-downstream-data-interface.md)，裁床例外看[测试桥](../cutting/customer-po-test-bridge.md)。
追查[华兴 BuzzBee 排期历史恢复与下载](../business/customer-order-center-business-process.md#customer-schedule-history)或[华登 Jakks 旧 SO 重传](../business/pilot-customer-po-template-mapping-rules.md#huadeng-jakks-legacy-so)时，分别对照[排期确认回归](../../backend/tests/test_buzzbee_confirmed_po.py)和[旧台账身份回归](../../backend/tests/test_customer_order_jakks_ledger_compat.py)。

<a id="mainland-invoice"></a>
## 大陆发票

[模板与厂区口径](../business/mainland-invoice-deployment.md#厂区模板台账回填与输出)承接单位、回填与打印格式。由[会计入口](../../src/views/MainlandInvoiceView.vue)进入[独立应用](../../services/mainland-invoice)，[私有模板 API](../../backend/app/api/mainland_invoice.py)按本厂会计 `mainland_invoice:generate` 复核。原件与生成文件在浏览器处理，此接口无发票台账写入或对应迁移。[授权测试](../../backend/tests/test_mainland_invoice_api.py) · [模板验证](../../backend/tests/test_mainland_invoice_templates.py)。
