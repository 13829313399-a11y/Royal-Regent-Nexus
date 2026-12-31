# 人员与权限轻流程实现

本次依据 `rrn_permission_handoff_20261013.zip` 实施。基线 HEAD 为
`17775d8fa89c39b69d82c0aee140741f2e73300f`，9 个证据文件哈希一致。
原有 `src/features/collaboration/connect.css` 和 `test-artifacts/` 不属于本次修改。

## 已实现的流程与复用边界

1. 增量岗位待办/不可变事件，员工白名单接口，管理范围过滤的统一队列。
2. 复用 IAM 锁、实际权限矩阵、任职计划、固定角色版本和回执。
   注册抽取 flush-only 事务内核；在职替换只针对当前主职，不调用注册清理。
3. 同屏自动预览/确认、员工个人入口、通知 dispatcher 与身份刷新。
4. 隔离 SQLite/PostgreSQL、迁移与回滚、真实浏览器和独立复核。

高级任职、独立系统权限、供应商权限、预约、交接和旧注册/密码恢复入口继续保留。
不自动提交 Git，不改生产配置或业务数据库。迁移只在隔离测试库演练。

## 需求追踪

| 需求 | 实现与复用 | 执行证据 |
|---|---|---|
| R01 注册一次确认与授权 | `position_workbench.py`、`position_workbench_plan.py`、`system.py`/`identity_registration.py` 的 flush-only 内核；单事务回执、账号、主职和 outbox | 注册正常/异常回滚集成测试 |
| R02 员工声明不改权 | `MyPositionPanel.vue`、`AccountMenu.vue`、`position_reviews.py`、严格 schema、`PositionReview`/事件与 0160 迁移 | 自助声明/越权字段/IDOR/修改/退回/撤回测试，employee-390.jpg |
| R03 管理员同屏 | `PositionWorkbench.vue`、`PositionReviewPane.vue`，待分配/全部人员/内置权限/历史，移动主从切换 | 六种视口、真实审批和 legacy-success.jpg |
| R04 真实固定方案 | 使用 fixed-v37 的 37 个内置职位、定义 hash 与 pinned `IamRoleVersion`，方案带可授范围。注册按组织、部门与申报职位推荐，管理员手动确认。[船务管理员](../business/shipping-management-contract.md#船务管理员与注册推荐) · [华康 C 仓库职位](#华康-c-仓库职位) | 目录变化冲突、旧版本保持、注册推荐与授权分离；final-admin-package.jpg |
| R05 保留或替换主职 | `position_workbench_plan.py` 仅替换当前 assignment 来源；保留沿用原固定版本/ceiling | 主职 id 保持、实际权限差异、旧角色不隐式升级 |
| R06 自动预览和风险 | 服务 SAVEPOINT 实际执行后回滚计算 tuple 差异；`usePositionReview.ts` 防抖/失效/过期/明确勾选 | 自动预览组件测试与 final-admin-risk-390.jpg |
| R07 独立来源 | 逐项 independent_allow 决策；保留 deny、系统、供应商及其他任职来源 | 四类独立来源同场景逐列/有效授权保持、future allow/deny、缺少处置 422 |
| R08 通知闭环 | `position_review_notifications.py`、`identity_outbox.py`、work-center registry/projection/route | 聚合/未知 kind/失败重试/无接收人、工作中心回归 |
| R09 并发与不明结果 | shared IAM lock、fresh_actor、fingerprint、唯一 open 索引、actor/command 回执；前端原命令重试 | PostgreSQL 独立连接竞态与 flush 后故障注入；竞争 edit/approve、响应丢失/receipt 恢复、改 body 冲突 |
| R10 范围与生命周期 | `position_workbench_read.py` 先完整 scope 后 total；functional org 不作 factory；scheduled/epoch 约束 | 跨范围/总务/未来来源/冻结/离职/注册历史与重申请回归 |
| R11 真失权 | 复用后端授权、identitySync，前端 effective_context_key 边界清数据 | 同 Cookie 的业务开单 201→403；同员工会话正式岗位刷新 |
| R12 兼容与回滚 | advanced/registration/position-reviews 路由保留，写闸门，兼容 kind，无破坏性数据回退 | 深链单元回归、关闭写闸门与非空 downgrade 拒绝；UI-off 独立开发实例中旧主页/兼容申请退回实测，rollback-success.jpg |
| R13 视觉键盘 | 局部 pw-* 样式、现有 token、原生 radio/select/disclosure、sticky 操作栏与焦点恢复 | 六种视口、完整键盘流；真实 200% 与 reduced-motion 动态补验通过；异步焦点回归 |

详细命令和范围见 `test-results.md`，52 条规格的覆盖/部分覆盖/未执行见 `acceptance-trace.md`；迁移/回滚见 `migration-report.md`；未验证事项见 `known-issues.md`。52 条规格没有被冒充为 52 项已通过测试。

## 本地可审阅入口

隔离验收使用 `http://127.0.0.1:5186/system/users`；员工入口 `http://localhost:5186/account/position`。数据文件位于本次临时 QA 目录，仅含合成人员。正常业务开发端口和真实数据库没有切换到该实例。补验以受控前台会话恢复隔离服务，当前地址可供本地复核；仅并发测试用 PostgreSQL 与独立 Playwright 测试浏览器已关闭。完整证据也保存在本目录。

源码处于当前工作树。文档/截图位于本目录，受既有 ignore 规则影响，尚未纳入 Git。若后续正式提交，应按明确路径纳入，不能使用 `git add -A` 吞入原有无关内容。

## 人员与权限办理行为

仅限有效、未设厂区上限的内置系统管理员（`admin` 全局绑定）进入人员与权限、权限方案、申请办理及操作记录。管理菜单、工作台、通知和直达地址同时执行。管理接口在各授权模式下统一检查系统管理员身份与显式禁止。历史厂区或部门权限角色、委派和单项允许均不能单独开放管理。所有员工仍可使用本人账号、头像、密码恢复、岗位资料和本人岗位申报，受理他人的申请仅限系统管理员。此规则不更改原任职或其他业务权限。

合并工作区的三个前置 UI 开关与 Studio 独立开关见[页面配置](../../src/components/iam/workspace/iam-navigation.ts)。人员与权限、权限方案、操作记录、账号菜单保留真实入口。首项只读选择；选择人员本身不创建待办。保留 `/` 搜索、通过原查询重置筛选、窄屏列表与详情的返回，以及预览、确认、退回和结果未知时的恢复。人数、状态、授权与影响范围来自当前过滤条件的真实接口。

### 华康 C 仓库职位

华康 C 的 PMC仓库（`huakang-c` / `pmc-warehouse`）设布料仓文员、布料仓主管、布料半成品仓文员、布料半成品仓主管。四个职位只登记任职，业务权限为零。主管头衔不带审批权，也不继承通用仓管、啤办任务查看或厂区数据访问权限。

注册选择常用职位只填写申报文字。组织和部门一致时按完整职位名推荐对应方案，管理员确认后才绑定。其他厂区、仓管部（`warehouse`）及集团总务不匹配，不能通过手选华康 C 业务范围代替实际任职。调离该部门时须明确移除原职位或结束对应任职。人员全景按真实员工计数，空岗不增加人数。

正式任职中单独新增这类职位时，其他任职、独立授权及显式拒绝保持原状。变更权限包时，若移除最后一个业务权限包而只保留登记职位，仍须确认清空。旧版单选换岗沿用原有替换规则，须核对预览中将移除的角色和个人例外。旧账号首次核实来源时，这四个职位只能跟随主职，不能独立保留。

[内置职位定义](../../backend/app/services/system_positions.py) · [任职与权限回归](../../backend/tests/test_huakang_c_warehouse_positions.py)

## 账号会话、恢复与认证页面

认证路由 `/login`、`/register`、`/reset-password`、`/change-password` 保持真实导航、跳到表单、字段错误关联、同浏览器恢复及注册待审回执。公开组织图只用实际返回的厂区和集团总务，名称完整可访问；聚焦可预览、Esc 解除。图示不代表在线或切厂。正式 Logo 保留原比例、16 秒翻转扫光及减少动态回退，品牌图在后台停帧。重置与强改密保留独立表单。

主站登录默认有效 12 小时。仅在本次登录明确勾选「保持登录 7 天」时，`POST /api/auth/login` 发送 `keep_signed_in: true`，服务端会话与 `rr_session` Cookie 同步延长至 7 天，从登录时起计算，使用中不自动续期。旧客户端省略字段仍为 12 小时。浏览器可记住账号用于回填，不保存明文密码，回填不会自动勾选。共用设备请勿勾选，用后主动退出。退出成功撤销当前会话，停用账号或改密撤销旧会话，改密成功的当前浏览器换发普通 12 小时会话。

账号凭证建立服务端会话。注册、同浏览器重置、岗位申报分别持久化。固定职位由后端目录维护，任职来源、生效时间、employment epoch 与显式拒绝共同决定实际权限。身份交接只转移允许接手的业务对象，历史作者和审计来源保留。集团总经理跨厂业务授权与系统管理员通配权分开。

人员界面展示实际登录账号。员工找回密码时可只填写姓名与联系电话或邮箱。未匹配账号的申请由超级管理员办理。首次批准前，超级管理员可在线下核实员工本人和原浏览器的申请编号后，选择或更正目标账号；审批记录保留原填信息、目标账号及核验依据。批准后，员工在原浏览器的四小时窗口内自行设置新密码，成功页提供实际登录账号。重新开放窗口沿用原批准账号。

默认入口在 `/system`。开发与兼容预览按构建开关选择界面。生产 Web 使用 Studio，构建时须同时开启 `VITE_IAM_IDENTITY_UI_ENABLED`、`VITE_POSITION_WORKBENCH_ENABLED`、`VITE_IAM_CONSOLIDATED_UI_ENABLED` 和 `VITE_IAM_STUDIO_ENABLED`。发布及回退按实际路由和组件验收静态包，运行与站点回执应与获准候选一致。[Web 成品验收](../aliyun-docker-deploy.md#iam-前端包验收与回退) 查看权限、身份写入和 Studio 写入各受后端控制。Studio 写入还须核对 `IAM_ACCESS_STUDIO_WRITES_ENABLED`、身份写入及授权模式等[服务端条件](../../backend/app/services/access_studio.py)。兼容深链、授权对账、回退及旧截图见[版本资料](../archive/README.md)。
