# 注塑排产中枢实施路线、API/IAM及验收合同

v1.1 | 供后续 Codex 分阶段实施。P0 只交付复核、验证材料与 P1 计划，禁止在本轮生成业务迁移、真实数据、修改权限或上线。启动阶段前阅读 [AGENTS.md](../../AGENTS.md)、[PROJECT_MEMORY.md](../../PROJECT_MEMORY.md)、[PRD](PRD.md)、[数据](DATA_CONTRACT.md)、[导入](IMPORT_CONTRACT.md)、[算法](SCHEDULER_CONTRACT.md)、[UI](UI_BRIEF.md)。实际检出源码、分支、HEAD、迁移图及用户最新要求优先，不把拟议路径当已实现。

## 1. 拟议代码组织

前端 src/views/InjectionPlanningWorkspace.vue；src/features/injection-planning/{workbench,gantt,master-data,importing,reporting,execution,board,history,components,composables,contracts.ts,navigation.ts}；src/api/injectionPlanning.ts。后端 app/api/injection_planning.py、app/models/injection_planning.py、app/schemas/injection_planning.py、app/services/injection_planning/{authz,master_data,calculations,compatibility,scheduler,execution,reporting,importing,queries,commands}。新表前缀 injection_planning_，先核对退役匹配规则及迁移heads，避免与旧表/接口冲突。采用现有数据库会话/事务/异常结构、审计、私有文件、worker能力，避免新开微服务或重写认证。

接入点：[router](../../src/router/index.ts)、[enterpriseMock](../../src/data/enterpriseMock.ts)、[useVisibleModules](../../src/composables/useVisibleModules.ts)、[pageAccessPolicy](../../src/config/pageAccessPolicy.ts)、[app store](../../src/stores/app.ts)、[backend main](../../backend/app/main.py)、[permission_codes](../../backend/app/services/permission_codes.py)。喷油域 [API](../../backend/app/api/spray_operations.py) 的厂区授权/修订/幂等、[导入](../../backend/app/services/spray_ops/imports.py) 的冻结预览作参考，不能直接复用其业务模型。旧 [入口测试](../../src/views/__tests__/productionModuleEntry.spec.ts) 明确保留占位，待正式接入时以同等/更强的新行为断言替换旧占位断言（四厂白名单、卡片/URL/权限）；[退役测试](../../backend/tests/test_injection_retirement.py) 继续保护旧接口/旧表/旧权限及啤办，不为新实现删弱断言。P1 工程迁移只在专用空库和获准的隔离副本演练。生产升级、正式导入、部署分别取得明确授权。每阶段重新读取目标源码 heads 和目标副本的版本、结构及恢复证据。

## 2. API 草案（所有业务路由 /api/injection-planning）

显式 factory_id 必填，后端验证允许厂区、IAM及资源归属；group不适用写。读接口返回 meta(factory_id, factory_revision, as_of, coverage, data_mode)、data、pagination；写命令 operation_id、expected_revision/实体版本、理由、typed payload，409冲突/422字段错误/403无权，重复同指纹返回回执。同ID不同内容拒绝。列表服务器端筛选/排序/分页或游标，导出使用同查询与权限；不将授权判断只放在Vue。路径与字段具体命名可在P0契约测试中调整并同步本文。

| 方法/路径 | 用途 |
| --- | --- |
| GET /access, /settings, /overview | 当前厂区许可、配置、真实统计 |
| GET /machines, /molds, /process-profiles, /demands | 主档/需求列表、筛选/分页及详情 |
| POST /master/{resource}/commands | 受权创建、版本化更新、停用/核对 |
| POST /demands/commands | 创建、确认、齐料、暂停、恢复、补数、订单更正 |
| POST /imports/sources | 原件上传及任务ID |
| GET /imports/{id}, /imports/{id}/rows, /imports/{id}/issues | 结构、源证据及异常 |
| POST /imports/{id}/preview, /confirm, /cancel | 冻结预览/确认/取消（路径完整为各自子资源） |
| GET /schedule/current, /schedule/window, /schedule/versions | 已发布计划、甘特、版本 |
| POST /schedule/drafts, /schedule/drafts/{id}/commands | 创建/手工改序/锁定/预览/求解；同一校验 |
| POST /schedule/drafts/{id}/publish | 独立发布权限，事务重验 |
| POST /compatibility/check | 只读匹配/规则理由，可在草稿调用 |
| GET /reports, /execution, /board, /history | 班次/现场/看板/历史 |
| POST /reports/commands, /execution/commands, /quality/commands | 登记有效啤、纠错、换模、异常、质量通过/失败 |
| GET /commands/{operation_id} | 本操作者回执及当前权限复验 |
| GET/POST /views, GET /exports | 用户视图与受权导出 |

P1 接口约定。缺失/空/重复的 factory 参数或格式无效返回 422；已识别的 group、华康 C/D 或合法厂无动作授权返回 403；已授权但未启用的合法厂返回明确的未启用状态，零业务数据。详情/原件以本厂与 ID 联查，其他厂的 ID 与不存在的 ID 同样 404。已登记的动作仍须检查厂区启用及对象归属。原件上传仅接收字节/私有引用，不向 API 发送本机路径。P1 需补模板版本的批准/停用、逐行及批量决策、期初/候选核对和受权回执接口，确定并发版本与失败语义。

长任务由受限worker处理，返回任务ID和进度/取消/重试；仅本次需求允许的异步服务机制，不在HTTP请求无限执行。响应、缓存和下载使用厂区、用户、权限版本及快照键；鉴权撤销即停止/清空；不通过静态公开目录暴露源文件。

## 3. IAM 权限建议（新命名空间，不恢复历史授权）

以下为候选 code suffix，最终按现有IAM登记、元数据、默认岗位/任职及厂区/部门规则核对；前缀 injection_planning:。不自动授予所有生产部/管理员跨厂操作，不改动已退役权限。查看/成本/质量/发布等分开；跨厂组权显式配置，后台任务与导出同等鉴权。

| 权限 | 典型岗位 |
| --- | --- |
| read / board_read / history_read | 排期、班组、主管 / 车间只读 / 授权历史 |
| master_write / settings_write / cost_read / cost_write | 工程、主档负责人、成本授权 |
| import_preview / import_confirm | 资料接管员 / 经批准的确认员 |
| demand_write / material_ready / plan_write | 排期员/PMC |
| plan_publish | 主管或授权排期发布员 |
| report_write / report_correct | 班次登记员 / 主管纠错 |
| execution_write / quality_confirm | 换模/班长 / QC及试装受权人员 |
| export / audit_read / group_read | 独立导出、审计、集团只读 |

board_read 投影不含成本、原件及非必需内部信息；查询/筛选/排序/统计/搜索/导出/错误信息也不能侧漏未授权字段。权限缺失默认拒绝；权限与工厂 ID 双重验证；显式拒绝、任职变更、账号切换即时生效。启用按厂区配置，其他三厂无样本不填模拟数据。生产发布前经岗位负责人授权确认。

P1 在 IAM 目录/元数据与厂区、岗位适用策略中登记本阶段用到的最小动作。模板批准/停用、原始文件下载与期初冲正（opening_correct）分别显式授权；混合成本的原件与逐格原值另验 cost_read，任何写入价格的导入另验 cost_write。无成本权可核对裁剪后的非敏感行，并用仅含非敏感目标的预览确认。board_read、history_read、未来 group_read 各有专用接口与投影。对字段搜索、排序、错误、历史、导出与异步回执同样执行投影。确认工序、QC 与成本岗位分离；导入确认不带计划发布权。

canonical 判权需传实际厂区与该动作适用的部门。当前系统管理员存在通配分支、总经理有显式允许/排除清单，新增业务码须归类；位置模板的部门敏感动作与厂区上限须核验。通配 IAM 成功不足以证明已获本次试点业务或跨厂操作授权；P1 对敏感/跨厂动作另核实受批的操作者及厂区范围，缺批准默认关闭。显式拒绝、权限目录停用、任职失效/撤回优先。全局认证与全局只读导航策略沿用，由新域做自己的范围和动作校验。

## 4. 分阶段交付与退出门槛

| 阶段 | 交付范围 | 退出门槛 |
| --- | --- | --- |
| P0 合同与架构 | 文档复核、华兴原件源审计、四厂入口契约、权限/数据模型评审、实际参数收集 | 核对字段/公式/状态与现场；未确认项有显式阻断；工作簿金样和原件访问方式；选择现行HEAD |
| P1 主档与接管 | 新迁移、机台/工模/工程工艺/厂区参数、导入预览与确认、期初/候选队列 | 真实华兴解析coverage，逐行核对接管，重复/并发/跨厂测试；缺失不变零；原件只读；不动旧域 |
| P2 日常替代Excel | 日计划完整字段、自定义筛选/搜索、手工队列/发布、时间计算、报工、质量/齐料、换模、看板、历史 | 与华兴现有队列并行核对，真实班次闭环、发布及报工互不覆盖，质量门与岗位核实，浏览器/设计评审 |
| P3 辅助排产 | 匹配理由、工模占用、交期预警、甘特、局部手工重排 | H01-H10、锁定/冲突/故障测试，全范围计算、实际历史与预测对照 |
| P4 智能排产 | 增量/局部/急单/全局建议、多目标、方案比较与发布 | 对同一确认数据集复现，0硬约束违规，保护正在生产；报告算法时限/未排、与人工计划对比（不虚报收益） |
| P5 四厂推广 | A/B/华登各自真实输入、配置与试点，集团只读；可选上下游桥接 | 每厂真实样本、金样/权限/开账及岗位验收独立通过，未验收厂区不开正式写 |

P0缺确切机安产能表、10A/40A等切换规则、机台胶量/宽度/材料限制、颜色深浅、工艺特殊模式参数、班次时段/节假日及质量门现场确认，不需要阻塞所有开发，但必须阻塞使用未确认数据的正式计算/上机；待核实项不要用演示值种子覆盖。华兴先行，四厂架构从第一天落地。

P1 分四步验收。先固定工作树/退役保护、四厂入口与 IAM 投影；再在隔离库实现版本化主档、实体模、需求计量及参数待核状态；然后做受限后台解析、映射/核对、冻结预览和脱敏证据；最后仅在隔离库联通受权确认、期初和接管候选，验证并发、恢复、投影及华兴逐行对照。未取得现场依据时可验证技术行为，P1 真实开账与 P2 日常切换各自单列签认。

## 5. 验收矩阵（每项实际证据与阶段版本关联）

| ID | 场景与通过标准 |
| --- | --- |
| A01 | 4个允许厂区卡片/同组件/不同数据；C/D/group禁止默认华兴，直接URL/API/详情ID/原件/导出越权拒绝；快速切厂/撤权不泄漏 |
| A02 | 新迁移在独立SQLite（如支持）及PostgreSQL副本升级；核对Alembic heads、数据完整、备份恢复、旧排程持续退役、啤办不变 |
| A03 | 源文件SHA、10表/隐藏/外链、稀疏大文件资源限额；行类型+表头+日期、AT/P错位、公式缓存/错误/前导零/空值、273行边界、旧1规格冲突、全部异常可追溯 |
| A04 | 期初与历史不双计；同原件/跨文件重复/移动行/重复单号/补数；确认幂等、并发/过期、取消/错误恢复及无静默覆盖 |
| A05 | 完整33字段、列显隐/排序/宽度/冻结、精确查询全部数据、复杂筛选、视图保存、复制粘贴校验、派生不可编辑、真实队列不被显示排序改变 |
| A06 | 数量/单位/多穴/多胶件/堵啤候选/超啤/净重/水口/价格/舍入/未知、标准产能与例外、3天/20天日期、跨周无周休/节假日、切换1.2且缺值未知 |
| A07 | 机安/宽度/机械手例外/料型/胶量/模具唯一性及跨厂、无匹配说明、工艺未知不放行、同机器与实体模互斥 |
| A08 | 齐料确认/撤销、暂停/恢复、试啤/签板/试装失败拦截批量、权限与纠错；QC实际岗位验收前不得宣称生产门禁通过 |
| A09 | 白夜班跨日、一班多单、有效啤数、零与未登记、重复提交/纠错/并发发布、完成释放工模；统计原因和换模转色按机台去重 |
| A10 | 手工及自动方案同硬约束，锁定不动、喷油优先、同权浅深、工艺不兼容不合并、紧急插单影响、故障重排、确定性、无解/时限理由 |
| A11 | 草稿不可见于正式大屏；发布快照全量校验、过期拒绝、回退新版本保留实绩、断线看板陈旧、成本信息不可见 |
| A12 | 真实华兴逐条开账与现场在机核对，完整班次/换模/质量/完工，历史与真实实绩标识；预测与实际误差指标按同口径留证 |
| A13 | 实际浏览器状态与视口、性能、键盘焦点、视觉独立设计评审；其他厂逐厂A01-A12复验 |
| A14 | 恢复演练、取消/纠错、服务重启、导入任务恢复、日志与备份；业务数据与私有原件不进Git |

工程验证：定向 pytest（新增 tests/injection_planning/ 等实际路径，含数据库并发与 PostgreSQL），保留既有退役/迁移/啤办/IAM测试；前端 npm run test:unit -- 实际测试路径、npm run typecheck:app、npm run typecheck:test、npm run build（按当前包提供的实际命令）；真实浏览器按项目规则。P0定义数据量与测试机配置：建议用真实76机规模附近及10k需求/大量班次合成负载，记录首屏、搜索、求解、导入峰值内存及交互延迟，验收目标由实测基线和岗位共同确认；避免将未测性能写为承诺。所有失败/阻塞单列。

## 6. Codex 执行约束与交接

每阶段独立工作区/任务，先确认HEAD/未提交文件、依据、计划和范围；复杂高风险使用 high-risk 或 high-risk-ui profile，遵循 [task lifecycle](../agent-routing/task-lifecycle.md) 和 [task-closeout](../../.agents/skills/task-closeout/SKILL.md)。先实现再真实验证，独立review、design-review（适用）、cross-review；未执行不能记PASS。不为通过测试删弱退役或授权保护；独立评审与现场验收不是同一件事。每阶段记录实际文件、命令和输出、基线/候选、迁移副本、浏览器截图（适用）、不足和下一阶段入口。文档、代码、测试及实际业务证据分别维护，现行规则变更原位更新并同步项目记忆。生产发布、正式导入、Git提交/推送/PR均需用户明确范围，不由本文自动授权。

A01–A14 是分阶段的产品与现场验收矩阵。P0 的源码核查、原件结构取证与现有退役回归仅作基线，不能代替 P1–P5 的功能验收。每项记录来源、实际环境、待核岗位、影响与放行条件；核实前只开发/验证不依赖该参数的部分。
