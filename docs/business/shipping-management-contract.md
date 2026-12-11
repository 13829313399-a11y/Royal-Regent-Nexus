# 船务管理单据与留存合同

PMC 船务按当前厂区核验邮件、排期、制表及留存权限。华兴的 DK 和 W217 使用本厂模板；其他厂的原件、导出与历史下载保持本厂范围。业务实现入口见[船务专题](../project-memory/warehouse.md#shipping-management)。

<a id="shipping-mail"></a>
### 船务邮箱同步

手动同步按所选厂区授权。「立即同步」旁显示处理中和完成回执，完成回执包括拉取、导入和生成的 SO 排期。连接中断时按本次请求编号查同步历史。重复提交同一编号返回已有结果，单个 API 进程内同一厂区同时只执行一轮同步。定时收件由现有开关控制。[同步接口](../../backend/app/api/shipping_mail.py) · [同步服务](../../backend/app/services/shipping_mail_account_service.py) · [页面回归](../../src/features/shipping-management/__tests__/shippingMailSyncFeedback.spec.ts)

<a id="shipping-desktop"></a>
### 船务表格桌面存档

新生成的 SO 出货单、W217 车单、车的出货单、补料单、卡板对账表及货号映射 CSV，在运行船务服务的电脑上保存一份。路径为 `桌面/船务表格/YYYY年/MM月/表格类型/`，按生成时间归档，货号映射在类型目录下再分厂区。同名同内容复用已有副本，不同内容加序号保留。Windows 使用系统登记的桌面位置，可用 `SHIPPING_DESKTOP_DIR` 指定其他桌面目录。[归档服务](../../backend/app/services/shipping_exports.py)

<a id="shipping-sheet-integers"></a>
### 船务出货单取整

货号映射按右上角选中的公司读取。现有 2020–2026 年年度出货登记属于华兴，年度登记通过船务厂区读权限提供。各公司分别合并本厂已生成的单据和当前浏览器中本厂手工新增、导入的记录。本厂删除记录只影响本厂列表和出货单的重量匹配。旧版未区分厂区的删除标记沿用到华兴。导出 CSV 按厂区分目录保存。[货号映射管理](../../src/features/shipping-management/ShippingCodeMappingPanel.vue) · [年度登记与导出接口](../../backend/app/api/shipping_mail.py)

「SO排出货单」的 DK 柜货单和「车的出货单」的盐田散货 W 车发货表，逐行四舍五入件数或箱数、毛重和净重，合计汇总取整后的明细。按装箱数计算时先将数量除以出箱数得到整数件数，按每箱重量计算时使用取整后的件数。DK、W217 及盐田散货车单只按明细备案货号从「货号映射」带入每箱毛重和每箱净重。货号仅去除首尾空白，按完整字符串核对，包括大小写、前导零和标点。唯一一组重量自动带入，存在不同组合时由制表人选用，未匹配的重量留空。更换货号清除旧重量，允许手填。页面与新导出使用同一规则。[页面计算](../../src/features/shipping-management/shipmentNumbers.ts) · [后端计算](../../backend/app/services/shipping_sheet_numbers.py)

<a id="shipping-truck-heading"></a>
### 船务车货单表头

盐田散货 W 车的「表格名称」默认由运输公司和出港口生成，手填后随邮件资料导入和草稿导出保留。Excel 主表头按保存的名称、入仓号和车辆资料生成。打开历史车货单时，如存档表头与当前记录生成的表头不同，打开重新生成的副本，保留原存档。[页面标题规则](../../src/features/shipping-management/truckTableName.ts) · [历史文件打开](../../backend/app/services/shipping_autogen.py)

华兴的「SO排出货单」和「车的出货单」在出货单表头共用品牌选择。品牌支持手填和下拉选择。下拉框打开时读取华兴已保存的 DK、W217 和车货单表头品牌，去重并过滤指定候选后显示。候选清理涉及 ROSS、WMU、CENTURY (CDS) 和曾用作品牌候选的固定洋行名单。历史单据上的品牌继续显示并可手填。盐田散货 W 车编辑表头品牌时，导出的品牌备注及沿用表头品牌的明细行同步更新，各行可单独填写品牌。[品牌选择](../../src/features/shipping-management/ShippingBrandField.vue) · [已保存品牌](../../backend/app/services/shipping_autogen.py)

<a id="shipping-so-w217"></a>
### 华兴 SO 排出货单 W217 车

在 SO 排出货单底部的操作栏切换「DK 柜货单」和「W车」，W 车工作簿对应「26年W217车」。两种单据也可在各自的明细搜索栏直接导出当前草稿，与底部生成按钮共用校验和下载流程。华兴邮件导入的「创建W车」用当前邮件准备 SO 资料，打开 W 车并选中该任务的邮件。选择后可导入明细并编辑出货表。W217 表头可选 FOB 或 EXW、农建壮或谢小美，支持手填，另有品牌选择和运输公司。表格名称默认按运输公司加 `3T车出货如下` 生成。手填后随导出记录保存，下次打开沿用；清空并离开输入框后恢复自动生成。XLSX 表头使用页面显示的名称。早期留存若只有自动生成的标题，可从标题带回运输公司。表头字段随 XLSX 保存。工作簿识别由既有接口按工作表名处理。编辑时可增删明细，超过模板的六个明细行位时，导出会扩展明细区并调整合计公式和签名区。数量可按箱数乘每箱件数计算，毛重和净重逐行取整数，SO 的 DK 柜货单、W217 及盐田散货车单统一按 `箱数 ×（每箱体积 ft³ ÷ 35.34）` 计算 CBM（m³）。来源只有总 CBM 时按实箱数反算单箱体积。旧 W217 留存重新下载或转补料时沿用生成时的换算系数。[表格切换](../../src/features/shipping-management/ShippingSoSchedulePanel.vue) · [工作簿与保存](../../backend/app/services/shipping_w217.py)

打开 W 车时载入最近保存的表头，制表日期默认填入打开当天的北京时间日期，可手动调整，导出时写入该日期。导入邮件时，表头与明细一起带入。收件人优先取邮件中的明确收件人，缺少时取收货商。运输公司和品牌取邮件资料区当前值，出货日期取明确的出货日期或关联排期的计划出货日。邮件缺少的表头值沿用当前草稿。撤销带入可恢复原明细及表头，并保留导入后手改的表头值。明细从一条空白录入行开始，也可通过货号搜索带入或手动添加。生成时按最后一条有内容的明细确定行数，续行备注计入明细。[明细编辑](../../src/features/shipping-management/ShippingW217SheetPanel.vue)

SO 排出货单（DK、W217）、车的出货单和补料单可在每条货物下方插入或移除一行空白。分隔跟随该条明细留存并导出，不占货物序号，不计入数量或重量。补料单从「DK柜货单」和「W车单」两个按钮选择本厂已导出的来源。W 车单内按华兴 SO W217 和盐田散货分组。可用合同号或备案货号筛选，选中留存后带入明细和分隔位置。同名 W217 按生成时间选择。W217 的件数、毛重及 CBM 沿用源单公式，车单无船名和 ETD 时留空。补料单明细保留逐行订舱号，补料表按货号和合同号汇总。

华兴两张出货单的邮件信息区将单封邮件的操作集中在「导入」，批量删除位于列表顶部。邮件解析、记录读取和排期补值均以当前选择为准，读取完成的当前资料用于创建。柜货单的合同与货号搜索位于柜货单自身，盐田散货 W 车可直接在出货表编辑车次、成交方式和表格名称。[邮件导入](../../src/features/shipping-management/ShippingEmailImportPanel.vue) · [邮件信息资料](../../src/features/shipping-management/ShippingGeneratedDocs.vue) · [柜货单](../../src/features/shipping-management/ShippingLoadingSheetPanel.vue)

华兴的 W 车、DK 柜货单和盐田散货车货单通过邮件资料及合同号、备案货号搜索取用排期数据。在出货明细同一行填齐合同号和备案货号，按回车或离开输入框后，只在本厂工厂排期单精确核对两个完整编号。唯一匹配带入当前行，多笔匹配时按 SO、港口、排期日期及货物资料选择。显示信息相同的候选需在原排期单核对。华兴的 DK 柜货单和散货车货单可用匹配的首条明细建立草稿，其余排期行由用户逐条带入。[工厂排期数据](../../backend/app/services/shipping_mail_service.py) · [出货明细核对](../../src/features/shipping-management/useFactoryScheduleRowLookup.ts)

W217 可撤销最近一次邮件导入或搜索带入，搜索追加当前草稿中缺少的合同和货号。邮件明细按各自的合同和备案货号校验，回填缺失明细或匹配关联排期时也核对邮件或手填的 PO。排期的逐行洋行、品牌、国家和单据编号随明细带入。来源有重量或体积且缺少实箱数时，先填写正整数箱数再生成出货单。修改箱数时按来源总 CBM 重算仍由来源提供的单箱体积，手填的单箱数字继续参与公式。[共同取数](../../src/features/shipping-management/shippingLoadingSources.ts) · [W217 明细换算](../../src/features/shipping-management/w217SourceLines.ts)

W217 明细下方显示本厂 W217 已导出出货单，支持搜索、查看记录、重新下载、本机打开和异常标记。新生成的记录在文件名前显示红点，查看详情或成功请求本机打开后清除。已读状态按浏览器、账号、厂区和导出记录保存。下载和打开根据所选留存重建工作簿。批量删除按本厂船务写权限一次处理选中的 W217 留存。[导出记录](../../src/features/shipping-management/ShippingW217ExportHistory.vue) · [记录服务](../../backend/app/services/shipping_w217.py)
