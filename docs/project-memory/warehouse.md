# 采购、库存与工程物料

[项目记忆](../../PROJECT_MEMORY.md) · [全部主题与验证入口](../agent-routing/context-index.md)

<a id="carton"></a>
## 纸箱采购与仓库

正单、样板单及杂单按厂共用台账。供应商送货与仓库实收分别留单，收货需记录实物数量和库位，改错走可追溯的更正或冲销。零价不能自行推定免费。月结使用已确认的价格与收发凭据，原始 Excel、箱唛版本及订单关联保留。

东康 21 列导入模板的「备注1」依次列原采购单号、订单备注、工艺和该纸张的说明，去重并过滤送货补录时生成的提示。补换行附结算与送货引用。合并采购号放在「备注2」，生产备注和送货备注留空。

基础资料的状态操作可对照[资料方案](../business/纸箱模块-基础资料建设方案.md)和[状态接口](../../backend/app/api/carton_materials.py)。旧仓库独立操作指引未找回。明细分为订单与收货、采购协同、基础资料与库存三册。

[纸箱模块业务逻辑说明书.md](../business/纸箱模块业务逻辑说明书.md) · [carton_procurement.py](../../backend/app/api/carton_procurement.py) · [test_carton_procurement_api.py](../../backend/tests/test_carton_procurement_api.py)

旧版字段和例外可追溯至[纸箱订单、送货与实收](../archive/memory/carton.md)、[纸箱采购协同、异常与价格](../archive/memory/carton-collaboration.md)、[纸箱基础资料、箱唛与库存](../archive/memory/carton-inventory.md)。

<a id="fabric"></a>
## 华康 C 布料仓与半成品仓

两个仓库各自保存单据、来源与流水。布料出库按实际卷、缸、库位和原单位，可分批发料。裁床提交申请，仓管实发，裁床按实物签收。申请数量、实发数量与裁床在手数量分别对账。退料关联原发料和仓库实收位置。

布料仓在「库存管理 → 委外加工」办理捆条和委外贴合，从「基础资料 → 加工厂」选择适用的加工厂。采购现成贴合料走采购收料。电绣、丝印由工程指定厂，工程提供可核实的指定厂之前，这两种工艺暂缓开单。仓库可手工开单、补纸单号，电子放产明细关联待接入。

委外单区分厂欠、已送待点收、累计实收和仓内可领。实发原料扣对应批次，登记到货保留送达凭证，点收时才按实收量入账。各部门凭单领用已经点收的批次。持裁床系统申请时，仓管从原申请选择匹配的委外回仓批次发料，再由裁床签收。委外单按同一库存流水更新可领量，仓管只登记一次出库。委外单内手填部门领用适用于部门持纸单来领的场景。[委外收发规则](../business/warehouse-framework-reuse-plan.md#布料仓委外单) · [委外回归](../../backend/tests/test_fabric_subcontract.py)

半成品仓从「订单管理 → 订单进度」按来源单号和行号登记已有放产明细，保留生产单、部位、布标、数量和单位。仓管按实际收货凭证入库，加工任务和批次关联同一放产明细，回仓和包装签收继承原发出单。工作看板可从待收货、加工在外、包装待签收和实收超计划打开对应明细或原单。[进度计算](../../backend/app/services/semi_order_progress.py)

仓管从原出库退料、裁床查看回传已有旧交接记录。裁床主动申请后由仓库验收的双边退料、半成品跨仓回执、同一张真实订单的跨部门配料和岗位试走均须单独核实。[仓库交接与未决事项](../archive/warehouse/progress-20261118.md)

[warehouse-framework-reuse-plan.md](../business/warehouse-framework-reuse-plan.md) · [warehouse_operations.py](../../backend/app/api/warehouse_operations.py) · [test_warehouse_operations.py](../../backend/tests/test_warehouse_operations.py)

旧版字段和例外可追溯至[布料仓、半成品仓与采购交接](../archive/memory/fabric.md)。

<a id="bom"></a>
## 华康 C 工程 BOM 与物料计划

工程维护版本、来源、物料匹配与用量依据，业务确认订单需求，采购按批准来源办单。工程版本的审批和向裁床发布是两步。试算、候选匹配或旧表的示例系数不能直接变成正式采购数量。

采购取整按已确认的需求 §6.4 执行，保留精确基本单位需求，完成损耗及有效供给抵扣后换算、汇总，再按采购单位向上取整数。§6.4.1 细化了换算字段、版本依据与示例。工程物料已支持可选采购单位换算，随物料审核版本和 BOM 快照冻结；新业务试算以精确分数汇总并显示含损耗毛需求的折合数量、整单位数量及差额。旧客户端遗漏字段保留原换算，旧回执及历史保持原结果。采购准备单的采购单位和拟订量由采购填写，正式净采购建议仍待供给资料接通。金蝶胶水样本的整千克进位触发配置尚待确认。

恢复或切换须按版本核对原始行和单位。[工程审批检查](../business/huakang-c-engineering-bom-approval-check.md)与[物料计划流程](../business/huakang-c-material-plan-workflow.md)分别说明职责。

[huakang-c-engineering-bom-requirements.md](../business/huakang-c-engineering-bom-requirements.md) · [engineering_bom.py](../../backend/app/api/engineering_bom.py) · [test_engineering_bom.py](../../backend/tests/test_engineering_bom.py)

旧版字段和例外可追溯至[工程 BOM 与物料接续](../archive/memory/bom.md)。

<a id="shipping-mail"></a>
## 船务邮箱同步

手动同步按所选厂区授权。「立即同步」旁显示处理中和完成回执，完成回执包括拉取、导入和生成的 SO 排期。连接中断时按本次请求编号查同步历史。重复提交同一编号返回已有结果，单个 API 进程内同一厂区同时只执行一轮同步。定时收件由现有开关控制。[同步接口](../../backend/app/api/shipping_mail.py) · [同步服务](../../backend/app/services/shipping_mail_account_service.py) · [页面回归](../../src/features/shipping-management/__tests__/shippingMailSyncFeedback.spec.ts)

<a id="shipping-sheet-integers"></a>
## 船务出货单取整

货号映射按右上角选中的公司读取。现有 2020–2026 年年度出货登记属于华兴，年度登记通过船务厂区读权限提供。各公司分别合并本厂已生成的单据和当前浏览器中本厂手工新增、导入的记录。本厂删除记录只影响本厂列表和出货单的重量匹配。旧版未区分厂区的删除标记沿用到华兴。导出 CSV 按厂区分目录保存。[货号映射管理](../../src/features/shipping-management/ShippingCodeMappingPanel.vue) · [年度登记与导出接口](../../backend/app/api/shipping_mail.py)

「SO排出货单」的 DK 柜货单和「车的出货单」的盐田散货 W 车发货表，逐行四舍五入件数或箱数、毛重和净重，合计汇总取整后的明细。按装箱数计算时先将数量除以出箱数得到整数件数，按每箱重量计算时使用取整后的件数。DK、W217 及盐田散货车单只按明细备案货号从「货号映射」带入每箱毛重和每箱净重。货号仅去除首尾空白，按完整字符串核对，包括大小写、前导零和标点。唯一一组重量自动带入，存在不同组合时由制表人选用，未匹配的重量留空。更换货号清除旧重量，允许手填。页面与新导出使用同一规则。[页面计算](../../src/features/shipping-management/shipmentNumbers.ts) · [后端计算](../../backend/app/services/shipping_sheet_numbers.py)

<a id="shipping-truck-heading"></a>
## 船务车货单表头

盐田散货 W 车的「表格名称」默认由运输公司和出港口生成，手填后随邮件资料导入和草稿导出保留。Excel 主表头按保存的名称、入仓号和车辆资料生成。打开历史车货单时，如存档表头与当前记录生成的表头不同，打开重新生成的副本，保留原存档。[页面标题规则](../../src/features/shipping-management/truckTableName.ts) · [历史文件打开](../../backend/app/services/shipping_autogen.py)

华兴的「SO排出货单」和「车的出货单」在出货单表头共用品牌选择。品牌支持手填和下拉选择。下拉框打开时读取华兴已保存的 DK、W217 和车货单表头品牌，与预设客户名单去重后显示。盐田散货 W 车编辑表头品牌时，导出的品牌备注及沿用表头品牌的明细行同步更新，各行可单独填写品牌。[品牌选择](../../src/features/shipping-management/ShippingBrandField.vue) · [已保存品牌](../../backend/app/services/shipping_autogen.py)

<a id="shipping-so-w217"></a>
## 华兴 SO 排出货单 W217 车

在 SO 排出货单底部的操作栏切换「DK 柜货单」和「W车」，W 车工作簿对应「26年W217车」。两种单据也可在各自的明细搜索栏直接导出当前草稿，与底部生成按钮共用校验和下载流程。华兴邮件导入的「创建W车」用当前邮件准备 SO 资料，打开 W 车并选中该任务的邮件。选择后可导入明细并编辑出货表。W217 表头可选 FOB 或 EXW、农建壮或谢小美，支持手填，另有品牌选择和运输公司。表格名称默认按运输公司加 `3T车出货如下` 生成。手填后随导出记录保存，下次打开沿用；清空并离开输入框后恢复自动生成。XLSX 表头使用页面显示的名称。早期留存若只有自动生成的标题，可从标题带回运输公司。表头字段随 XLSX 保存。工作簿识别由既有接口按工作表名处理。编辑时可增删明细，超过模板的六个明细行位时，导出会扩展明细区并调整合计公式和签名区。数量可按箱数乘每箱件数计算，毛重和净重逐行取整数，SO 的 DK 柜货单、W217 及盐田散货车单统一按 `箱数 ×（每箱体积 ft³ ÷ 35.34）` 计算 CBM（m³）。来源只有总 CBM 时按实箱数反算单箱体积。旧 W217 留存重新下载或转补料时沿用生成时的换算系数。[表格切换](../../src/features/shipping-management/ShippingSoSchedulePanel.vue) · [工作簿与保存](../../backend/app/services/shipping_w217.py)

打开 W 车时载入最近保存的表头，制表日期默认填入打开当天的北京时间日期，可手动调整，导出时写入该日期。导入邮件时，表头与明细一起带入。收件人优先取邮件中的明确收件人，缺少时取收货商。运输公司和品牌取邮件资料区当前值，出货日期取明确的出货日期或关联排期的计划出货日。邮件缺少的表头值沿用当前草稿。撤销带入可恢复原明细及表头，并保留导入后手改的表头值。明细从一条空白录入行开始，也可通过货号搜索带入或手动添加。生成时按最后一条有内容的明细确定行数，续行备注计入明细。[明细编辑](../../src/features/shipping-management/ShippingW217SheetPanel.vue)

SO 排出货单（DK、W217）、车的出货单和补料单可在每条货物下方插入或移除一行空白。分隔跟随该条明细留存并导出，不占货物序号，不计入数量或重量。补料单从「DK柜货单」和「W车单」两个按钮选择本厂已导出的来源。W 车单内按华兴 SO W217 和盐田散货分组。可用合同号或备案货号筛选，选中留存后带入明细和分隔位置。同名 W217 按生成时间选择。W217 的件数、毛重及 CBM 沿用源单公式，车单无船名和 ETD 时留空。补料单明细保留逐行订舱号，补料表按货号和合同号汇总。

华兴两张出货单的邮件信息区将单封邮件的操作集中在「导入」，批量删除位于列表顶部。邮件解析、记录读取和排期补值均以当前选择为准，读取完成的当前资料用于创建。柜货单的合同与货号搜索位于柜货单自身，盐田散货 W 车可直接在出货表编辑车次、成交方式和表格名称。[邮件导入](../../src/features/shipping-management/ShippingEmailImportPanel.vue) · [邮件信息资料](../../src/features/shipping-management/ShippingGeneratedDocs.vue) · [柜货单](../../src/features/shipping-management/ShippingLoadingSheetPanel.vue)

华兴的 W 车、DK 柜货单和盐田散货车货单通过邮件资料及合同号、备案货号搜索取用排期数据。在出货明细同一行填齐合同号和备案货号，按回车或离开输入框后，只在本厂工厂排期单精确核对两个完整编号。唯一匹配带入当前行，多笔匹配时按 SO、港口、排期日期及货物资料选择。显示信息相同的候选需在原排期单核对。华兴的 DK 柜货单和散货车货单可用匹配的首条明细建立草稿，其余排期行由用户逐条带入。[工厂排期数据](../../backend/app/services/shipping_mail_service.py) · [出货明细核对](../../src/features/shipping-management/useFactoryScheduleRowLookup.ts)

W217 可撤销最近一次邮件导入或搜索带入，搜索追加当前草稿中缺少的合同和货号。邮件明细按各自的合同和备案货号校验，回填缺失明细或匹配关联排期时也核对邮件或手填的 PO。排期的逐行洋行、品牌、国家和单据编号随明细带入。来源有重量或体积且缺少实箱数时，先填写正整数箱数再生成出货单。修改箱数时按来源总 CBM 重算仍由来源提供的单箱体积，手填的单箱数字继续参与公式。[共同取数](../../src/features/shipping-management/shippingLoadingSources.ts) · [W217 明细换算](../../src/features/shipping-management/w217SourceLines.ts)

W217 明细下方显示本厂 W217 已导出出货单，支持搜索、查看记录、重新下载、本机打开和异常标记。新生成的记录在文件名前显示红点，查看详情或成功请求本机打开后清除。已读状态按浏览器、账号、厂区和导出记录保存。下载和打开根据所选留存重建工作簿。批量删除按本厂船务写权限一次处理选中的 W217 留存。[导出记录](../../src/features/shipping-management/ShippingW217ExportHistory.vue) · [记录服务](../../backend/app/services/shipping_w217.py)
