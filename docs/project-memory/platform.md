# 账号、门户与工作台

[业务地图](../../PROJECT_MEMORY.md) · 集团身份为 `group`，六厂标识为 `huakang-a` 至 `huakang-d`、`huadeng`、`huaxing`。按厂选择、岗位任职及服务端对具体动作的授权分别核对。

<a id="iam"></a>
## 账号、IAM、组织与厂区权限

[会话与账号恢复合同](../position-workbench/implementation-map.md#账号会话恢复与认证页面)涵盖 12 小时默认会话、主动勾选的 7 日会话、注册、四小时原浏览器重置、账号交接及认证品牌。[办理行为](../position-workbench/implementation-map.md#人员与权限办理行为)与[生产静态包开关](../aliyun-docker-deploy.md#iam-前端包验收与回退)分别核对。生产授权模式、身份写入及 Studio 写开关由目标环境确认。
从[工作区导航](../../src/components/iam/workspace/iam-navigation.ts)到[认证 API](../../backend/app/api/auth.py)、[身份 API](../../backend/app/api/identity.py)。跨厂检查先看[can 与授权决策](../../backend/app/services/auth.py)、[有效任职解析](../../backend/app/services/identity_resolver.py)、[权限码](../../backend/app/services/permission_codes.py)。集团总经理跨厂业务权、系统管理员通配权分别管理。仅内置系统管理员能进入人员与权限管理，其他员工保留本人账号及岗位申报入口。确认任职生效期、epoch、有效拒绝及旧会话撤销。
[身份 Schema](../../backend/app/schemas/identity.py) · [AuthUserPermissionOverride 与会话](../../backend/app/models/auth.py) · [任职模型](../../backend/app/models/identity.py) · [任职周期迁移](../../backend/alembic/versions/20260926_0125_identity_lifecycle.py) · [各授权模式回归](../../backend/tests/test_iam_identity_mode.py) · [IAM API 回归](../../backend/tests/test_iam_api.py)。

<a id="dashboard"></a>
## 集团首页

业务入口按身份和选定厂区过滤，常用入口须已保存且主部门与范围匹配。待办复用铃铛授权快照；运营指标、厂区评分、跨厂时间轴及模块健康度为静态示例，默认展开，按账号记住折叠选择。转正式指标前确认来源、口径、厂区与权限。
主动登录或强改密后直达首页，横幅显示业务日期、星期和当前工作台，RR 徽章展开并扫光，入口依次上浮，待办稳定。已有会话在同一浏览器按账号和业务日最多一次简版。内部导航返回门户时立体图标与入口轻错峰，真实悬停可接管。新输入、切换身份或厂区打断动效，轻动效、关闭及系统减少动态时跳过自动播放。
[首页](../../src/views/DashboardView.vue) · [入场合同测试](../../src/components/aurora/__tests__/homeWelcome.spec.ts) · [状态、权限摘要、减少动态与样式隔离测试](../../src/components/dashboard/__tests__/dashboardVisual.spec.ts)。

<a id="portal"></a>
<a id="catalog"></a>
## 部门门户、目录与共享壳层

七个部门、主页、公共工具、事项、私信、成员目录和我的空间共享导航、通知与入口搜索。Ctrl/⌘+K 打开全局搜索，工作台的 `/` 聚焦事项搜索。组合输入和弹窗保持键盘优先；切换全局厂区时保留页面合法的筛选和会话参数。独立业务全页仍按各自路由工作。
部门目录要求 URL 与已选具体厂区一致；集团提示选厂。悬停或键盘聚焦查看图标说明、Esc 关闭。按部门过滤后再合并相同目标，常用入口同样核验范围。无目标卡片只显示说明，规划卡片接入或移除由业务决定。
[AppShell](../../src/components/layout/AppShell.vue) · [部门页](../../src/views/ModuleCenterView.vue) · [目录解析](../../src/components/aurora/catalog.ts) · [路由准入](../../src/config/pageAccessPolicy.ts) · [厂区切换](../../src/views/__tests__/moduleCenterFactoryScope.spec.ts) · [入口回归](../../src/views/__tests__/productionModuleEntry.spec.ts)。共享壳通过业务模块的 API 读写，页面可见性不产生数据授权。

<a id="work-center"></a>
## 事项工作台与通知

[快照、责任与阅读范围](../work-center/IMPLEMENTATION.md#快照责任与阅读范围)说明同一快照的统计、分面、分页与详情，稍后提醒、个人已读和源业务完结各自独立。新来源明确责任人、可见性、完成条件与返回原单入口。
[页面](../../src/views/NotificationCenterView.vue) → [API](../../backend/app/api/work_center.py) → [authorized_rows／snapshot](../../backend/app/services/work_center/service.py)、[来源注册 scoped／current_query](../../backend/app/services/work_center/registry.py)。[Schema](../../backend/app/schemas/work_center.py) · [Model](../../backend/app/models/work_center.py) · [迁移](../../backend/alembic/versions/20260928_0126_work_center.py)。
[API 测试](../../backend/tests/test_work_center_api.py)含 `test_snapshot_is_one_read_transaction_during_concurrent_completion` 及 `test_identity_approval_reads_only_changes_linked_to_this_recipient`，分别覆盖并发完结和当前收件人授权。

<a id="collaboration"></a>
## 成员协作

内部成员在 `/people` 和 `/messages` 使用同一个工作台。通讯录按主岗统计组织和部门的在线人数及总人数，档案列出有效兼职。历史会话仅在对方仍具内部资格且任期匹配时提供现职资料。分享单据的可见字段由接收方当次读取权限决定。

关闭前端私信开关时，顶栏、内部业务全页微入口和 `/people` 均可查人，协作 API 请求数为零。仅关闭服务端私信时，每个已登录页面会话可探测一次能力。桌面侧栏支持原地回复，手机侧栏约束焦点与滚动。业务弹窗优先，关闭侧栏保留本机与云端草稿。
[成员与聊天面板](../../src/features/collaboration/CollaborationHost.vue) → [协作 API](../../backend/app/api/collaboration.py)、[成员与消息服务](../../backend/app/services/collaboration/core.py)、[分享引用鉴权](../../backend/app/services/collaboration/references.py)。[Schema](../../backend/app/schemas/collaboration.py) · [Model](../../backend/app/models/collaboration.py) · [迁移](../../backend/alembic/versions/20261010_0156_member_collaboration.py) · [业务回归](../../backend/tests/test_collaboration.py) · [PostgreSQL 回归](../../backend/tests/test_collaboration_postgres.py) · [面板恢复](../../src/features/collaboration/__tests__)。

<a id="assistant"></a>
## 曜灵助手

[运行与面板合同](../assistant/RUNBOOK.md)管理注册锚点、滚动和真实能力。[会话与 SSE](../assistant/DURABLE_RUNS.md)绑定用户、任职和请求；引用业务事实先核对来源权限。[API](../../backend/app/api/assistant.py) · [前端](../../src/features/assistant) · [接口测试](../../backend/tests/test_assistant_api.py)。旧库的 0188/0189 身份按[迁移说明](../assistant/MIGRATION_IDENTITY.md)核对。
