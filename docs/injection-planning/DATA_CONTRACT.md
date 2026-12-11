# 注塑排产统一数据合同

v1.1 | 华兴样本及用户确认，其他厂可配置；标记 C 已确认/源事实，D 设计，U 待核实。业务时间 Asia/Shanghai，存储时间戳 UTC 带偏移，日期按业务日，不使用浏览器默认时区。数量整数啤/套或工程确认的单位，重量与价格 Decimal/Numeric；空值、零、错误、未适用必须区分；原始编号保留文本/前导零/空格，规范化键独立保存，不破坏原文。导入原始 Excel 缓存不是已验证业务事实。

## 1. 计划表逐列映射

以下列坐标属于华兴 v1 原件，第3行字段，第146行重复表头。v2 以批次签名读取独立布局，坐标差异见[新版结构](IMPORT_CONTRACT.md#11-月-26-日-sheet1-结构)。机台分隔行不按订单字段解释。列名与实体字段不同，可显示原名称并加说明；所有用户指定33字段保留可查看，敏感价格按权限投影。表中「用途」含来源、单位及关键限制；派生值禁止直接编辑。未确认的辅助字段作为原始证据可查，不假造标准字段。

| 列 | 原表名 | 标准键（建议） | 用途、来源、校验 |
| --- | --- | --- | --- |
| A | 机位（146行） | source_machine_marker | C 机台分隔行结构，非订单身份 |
| B | 机号 | machine_id | C 机台关联；待排可空，历史机号不能证明在机 |
| C | 无表头 | source_group_marker | C COUNTIF辅助，不入正式事实 |
| D | 是否全自动 | automation_mode | C 全自动等原值；机台默认/任务快照，非布尔强猜 |
| E | 备注 | dispatch_note_raw, hold, priority | C 特急/暂停/修模/改模/数量指令/▲等；原文及状态独立 |
| F | 机型 | mold_spec_raw, min_machine_a | C 工模最低机安 A及特殊描述，VLOOKUP机安表；后缀未核实不得丢弃 |
| G | 工模 | mold_code, mold_id | C 模号文本与实体模 ID；分隔行G为机器规格 |
| H | 名称 | demand_name | C 胶件/本次需求名称，非唯一 |
| I | 单号 | order_no | C 可重复、补数/未下单；内部需求ID独立 |
| J | 货号 | product_code | C 产品货号文本，与工程/订单来源关联 |
| K | 数量(套) | required_set_qty | C 套；工程用量换算；待补数可能按胶件数量 |
| L | 订单数 | required_shot_qty | C 啤，工程版本换算；旧值核对，不能盲目覆盖 |
| M | 已啤数 | completed_effective_shots | C 有效啤（扣次品）；期初+后续有效报工净额 |
| N | 欠数 | shot_balance, remaining_shots | C L-M保留有符号差；排产用 max(0,差)，另记超啤 |
| O | 计划目标/计划日目标 | daily_shot_target | C 啤/24h，按机台安数固定标准；接管保留原任务值，差异审核 |
| P | 水口比例 | allowed_runner_ratio, planned_runner_ratio | C 混料中水口料占比；Decimal 0..1，空未知；计划采用比例D不得大于确认上限 |
| Q | 颜色 | color_id, color_raw | C 颜色名称及深浅等级（等级人工维护） |
| R | 色粉 | pigment_code | C 色粉/色种标识文本；同色不同色粉不可直接当免洗 |
| S | 用料 | material_recipe_id, material_raw | C 原料类型/牌号/配方；关联集团原料主档不创造未确认物料 |
| T | 净重 | net_weight_g_per_shot | C 胶件整啤净重g，不含水口；工艺版本 |
| U | 毛重 | gross_weight_g_per_shot_candidate | U 保留原值，是否含水口待确认，不替代所需胶量 |
| V | 用料重（KG） | estimated_material_kg | C 原表是有符号 N×T/1000×1.01。系统预算以 remaining_shots×净重/1000×1.01 计算，负差转超啤，缺输入结果为空 |
| W | 单价/啤 | price_per_shot | C 工程维护机安计价，按已确认规则取版本；币种U，缺失不阻排产 |
| X | 外发单价 | estimated_remaining_process_amount | C 原公式 W×N，是金额；展示原字段别名，非外发结算 |
| Y | 比例 | source_ratio_raw | U 原值留证，不参与计算 |
| Z | 下单期 | order_date | C 业务下单日期 |
| AA | 开始交货期 | delivery_start_date_candidate | U 保留日期候选，不自动认定最终交期 |
| AB | 交货完成期 | internal_due_date | C 注塑内部期限，通常比最终交期提前20天；导入不得再减20 |
| AC | 转模参考时间 | mold_change_minutes | C 原公式小时×1.2，存分钟；缺规格未知 |
| AD | 转色参考时间 | color_change_minutes | C 同上 |
| AE | 转模/色时间 | setup_minutes | C 同机前序/本任务工模、颜色；D 加料/色粉/模式校验 |
| AF | 机/模故时间 | downtime_minutes, legacy_week_delta | C 原WEEKNUM差不是实绩；只保留旧值，D 独立停机事件 |
| AG | 计划生产期 | planned_start_at | C 预计开啤，任务队列、资源、日历计算 |
| AH | 计划完成期 | planned_end_at | C 欠数/目标等预测，非实际完工 |
| AI | 计划完成月 | completion_month | C 从AH取业务年月；未排/缺数据=null |
| AJ | 入库期 | estimated_stock_in_at | C AH+默认3天加工预留，非实际入库 |
| AK | 交期差 | delivery_slack_days | C AB-AJ，以天显示负数风险；缺输入=null |
| AL | 是否喷油 | requires_spray | C 喷油标识及AS备注候选；矛盾需核对，不能空即否 |
| AM | 啤货天数 | source_run_days | U 辅助原值，新的剩余时长由系统计算 |
| AN | 每班结束时间 | shift_end_at | C 班次结束，实际班次边界按配置 |
| AO | 时间 | source_time_raw | U 第2行AN-AG辅助，不直接映射实绩 |
| AP | 每班计划啤数 | shift_target_shots | C 原第2行AO×O；D 按班次有效时长和标准目标 |
| AQ | 机型 | source_machine_type_raw | U 缺足够样本 |
| AR | 仓库 | warehouse_id, requires_sample_approval, requires_trial_assembly | C 仓库/签板/试装混用，拆为3独立事实；仓库按客户关联 |
| AS | 备注 | process_note_raw, process_tags | C 喷油/堵啤/转水口/复模等；标签候选需核实关键规则 |
| AT | 走货期 | source_at_raw, mold_width_mm_candidate | C 部分公式查机安U宽度，如AT78=330；逐值核对，非统一日期 |
| AU | 单双臂 | robot_arm_requirement | C 工模取件需求；允许胶件单一的双臂模上单臂机 |
| AV | 夹具 | gripper_raw | C 取件方式/夹具；暂无硬限制 |
| AW | 白班 | source_day_shift_aux | U 辅助显示，不能与动态列双计 |
| AX | 夜班 | source_night_shift_aux | U 同上 |
| AY-AZ | 无明确表头 | source_extra | U 预留/辅助 |
| BA起 | 日期+白班/夜班 | report.business_date, shift, effective_shots | C 动态列按日期/班次配对，非固定列；未登记≠0 |
| 第2行 | 汇总/当前日 | overview | C H2=sum(N:N)、R2超期行数，系统按范围和有效记录重算 |

▲保留原文及相邻关系：用户说明连续标注代表不同工模，标注后未标注为两个一样的工模；不得据此自动新建实体模或认定紧急。特急文本独立处理。原表部分值有 VLOOKUP 首条命中、错位及空值，不能盲信。2025历史AV气剪与当前夹具不同；补数P为补数原因不是水口比例。

## 2. 其他工作表字典

| 工作表 | 列 | 含义/来源 |
| --- | --- | --- |
| 机台完成时间 | A/B/C/D/E | 机台/最后一模预计完成(MAXIFS AH按B)/机安吨位/机型/机械手；B派生 |
| 同上 | F/G/H | F未定义；G/H改造、材料、螺杆等文字证据，需确认现行能力 |
| 同上 | I/J/K/L/M | 类型/啤数/比例/模具数量/平均啤数；历史公式按L啤数汇总但按K套数计行，非去重工模数，首版不继承该错误 |
| 机安 | A/B/G/H/I | 模号/名称/安数及附加要求/单双臂/吸盘夹子等 |
| 机安 | J/K/L/M/N | 颜色/编号(色粉候选U)/用料/工程重量g(口径U)/是否潜水(原文) |
| 机安 | O/P/Q | 备注/是否可上自动拉/建议 |
| 机安 | T/U/V/W | 长或厚mm/宽mm/高mm/模具重量kg；C-F、R-S无明确字段 |
| 单价 | A/B/C/D/E/F | 序号/物料编号/客户/塑胶货号/工模编号/胶件名称 |
| 单价 | G/H/I/J/K | 表头H颜色、I色粉、J原料名称、K用料；样本G红色/H90688/IABS/K牌号，错位，逐字段审核 |
| 单价 | P/Q/R/S/T/U | 整啤净重g/胶件单净重g/整啤总腔数/套数(口径核对)/本行胶件每啤出模数/每套用量；样本4–5行重复整啤P、R，逐胶件按T验证，整啤值只取一次 |
| 单价 | V/W/X/Y/Z/AA | 参考机安/模具日产量/机台价(周期U)/胶件啤工价/单价(R×Y样本)/备注 |
| 每班啤数记录 | A/B/C/D/E/F/G/H | 序号/业务日/A-B班组/白夜班/目标啤/实际有效啤/达成率/未达标机台数 |
| 同上 | I-R/S | 转模、转色、调色、机坏、模坏、无料、无色粉、待单、立式机待单、啤版（均按涉及机台数）/备注 |
| 转模转色 | A-H/J-Q | 日期、总机台、开机台、转模、转色、两者合计、比例、插单备注；同一台同日有无转模/转色分别去重，左右表差异不管 |
| 补数 | 与计划表同结构，P例外 | P补数原因；隐藏表，历史重复风险，保留来源 |
| 已啤记录2024/25/26 | 计划表相近、版本差异 | 历史证据，计划日期不等于实际日期；未经核实不进入实绩或产能训练 |

## 3. 规范化实体与约束（D）

| 实体 | 关键字段/关联 |
| --- | --- |
| factory_settings / calendars / shift_definitions | factory_id, revision, timezone, 20天提前、3天预留、1%损耗、日历停工、班次时段、切换参数/容量版本 |
| workshops / machines | factory_id, workshop_id, code, A, tonnage, type, automation, robot, accepted_materials及牌号/限制, max_width_mm, effective_injection_g/料型, capability_version, state；厂区+code唯一 |
| mold_definitions / mold_instances | code/name与实体instance_id、当前厂区、宽/长/高/重、最低A、取件、特别要求、状态、版本；复模逐实体建档；不因代码或▲自动复制 |
| process_profiles / process_outputs | mold definition/instance适用范围、工程版本、mode(标准/堵啤/转水口)、材料配方、色粉、颜色、净重/实际所需注射胶量、每种胶件出模数、工程每套用量、生产参数/价格版本 |
| production_demands / demand_outputs | factory_id, stable id, source order/line/occurrence/补数关联, product/customer, 工艺版本快照, required sets/shots, internal_due, final_due(optional), 齐料确认人/时间, hold/reason, spray, warehouse, priority, quality flags |
| schedule_versions / tasks | factory_id, revision, base_revision, status, author, released_at, demand_id, instance_id, machine_id, sequence, target, start/end, setup, locked, task_type, actual progress references；同机及同实体模时间不得重叠 |
| opening_balances / production_reports / report_corrections | demand/task/machine/instance关联、截止、business_date、shift_id、有效啤整数、operation_id、确认人、原记录版本及纠正链；禁止重叠期初/重放 |
| execution_events / quality_checks / downtime_events | 试啤/签板/试装、换模/换色、停机原因及时间、实际开完工；权限与审核状态，试啤不自动计有效量 |
| import_sources / profiles / batches / evidence / issues / decisions | 厂区、原件哈希及私有路径、结构签名/模板版本、来源坐标/原值/公式/缓存、校验与决策、冻结预览、确认回执 |
| operation_receipts / audit_logs / user_views | 幂等命令指纹、结果、操作人及前后版本；用户+厂区+视图配置 |

每条业务关系同时验证厂区及主键，必要组合FK/唯一约束；全局实体模 ID 与当前归属避免同一实物跨厂重复分配，首版无跨厂调拨。工程资料可引用集团已确认主档，需求采用版本快照，历史不随主档修改。工模身份、订单身份、工艺版本、排产任务、报工、入库是独立对象。成本权限不仅列表，还涵盖搜索、详情、导出、原件、审计及AI。未知状态不可隐式视为允许。

P1 模型把资料是否确认、机台是否实际在机、候选队列是否核对分开。需求可以没有正式单号、机台或任务。期初的计量对象是本厂稳定需求及其经批准的输出/分摊口径，机台、实体模和原行仅作来源，拆任务或移机不再建同量期初。记录认可的单位、截止、来源、确认人、修订及冲正关系，约束同一计量对象/期间只有一个生效开账依据。需求拆分、同模多订单保留显式分配行，分配净额合计与原始一次啤数守恒。身份或分摊未核定时保留来源候选。

业务表以 `(factory_id, id)` 建唯一候选键及同厂组合外键。模具定义码可以重复，实体用独立全局 ID 和唯一当前归属；复模须具独立实物凭据。工程/价格/规则版本记录生效区间与批准依据，同一适用条件重叠待核。集团物料仅引用现有稳定标识，客户对应仓库按厂配置。正式数量、已核实的原啤数、折算差异、工艺快照分别保存。载入的行顺序属于接管候选，不产生已发布任务或实际开工。

## 4. 数据状态和校验分层

源事实状态：raw → mapped → review_required / valid → confirmed / ignored（有理由）。需求状态：draft/incomplete、waiting_material、ready、paused、cancelled、completed；执行状态：queued、setup、trial、quality_hold、running、paused、finished；计划状态：draft、published、superseded；互相独立且有状态迁移审计。齐料由排期员确认；撤销齐料阻止未开工任务实际开工，并触发异常/重新评估，不抹除实绩。新产品签板、改模试装通过后批量生产（D，QC现场门禁需确认）；失败留hold。报工只记录有效啤数，允许分班多任务及纠错，不要求逐件不良。负差另记超啤，不能产生负工时或负用料；取消/暂停保留历史。

保存草稿可缺失大部分输入；自动排产需明确需求ID、实体模/批准工艺、数量/已完成量、有效目标、机台能力/特殊约束、内部期限或人工例外、齐料、可用状态、已确认颜色/材料（按需）和切换成本（需要时）。缺净重/单价不一定阻塞排产，但用料/金额未知；胶量匹配不可用净重直接替代。无有效可匹配机台应列原因。所有系统派生字段只由后端生成；任务当前已生产量不可由导入或重新排程覆盖。

## 历史退役迁移身份

接管表由审核过的 Alembic 迁移创建。后端启动的 [create_all 过滤](../../backend/app/db.py)排除 `injection_planning_*`，启动成功不代表迁移已生效。

已发布的退役版本 `20261116_inj_retire` 以 `20261116_0195` 为父版本，在 `20261121_inj_merge` 与 `20261119_0197` 汇合。升级会删除旧排程表和专属授权，并检查其他业务依赖。部署前须停止相关写入，备份数据库与私有文件，在独立副本验证升级、恢复和其他业务数据。遇到同名迁移以 `20261107_0193` 为父版本的早期草稿时，先核对实际库结构与迁移来源。[退役迁移](../../backend/alembic/versions/20261116_inj_retire_scheduling.py) · [退役测试](../../backend/tests/test_injection_retirement.py)
