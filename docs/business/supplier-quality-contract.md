# 供应商质量管理（Supplier Quality Management）

侧边栏 QC 下方的独立入口打开本厂供应商看板。`/supplier-quality/mobile` 打开手机来料登记。两端都可带集团已有的 `?factory=huaxing` 等厂区上下文。页面经过主站路由守卫，未登录时保留原目的地址。集团级上下文仅提示选择厂区。

## 开发与主线同步

- 使用独立 Git worktree，在 `feature/iqc` 或 `feature/iqc-*` 工作；不在 QC 日常工作区或 main 开发。已有分支被占用时使用已绑定的工作区，不重复 checkout。
- 在供应商质量功能工作区开始任务时先 `git status -sb`，核对分支、已有改动和进行中的 Git 操作。获准整合分支且工作区干净后运行 `sh scripts/iqc-sync.sh`，先合并存在的远端同名分支，再合并 `origin/main`。提交或创建 PR 前再次核对远端，并遵循[仓库 Git 授权约定](../../AGENTS.md#安全与业务真实性)。有未提交工作时先核实并保存；合并冲突时保留现场，逐项核实两边内容，解决后测试并在授权范围内提交，也可用 `git merge --abort` 退出本次合并。禁用 reset、clean 和强推。
- 前端按锁文件 `npm ci`；Python 使用独立 `backend/.venv`，如 `uv venv backend/.venv --python 3.12`、`uv pip install --python backend/.venv/bin/python -r backend/requirements.txt`。需 Node 支持 `node:sqlite`，Python 的 SQLite 需含 JSON、窗口函数和 FTS5 trigram。
- 一键启动（macOS/Linux）：**`python3 scripts/iqc-dev.py`**，Ctrl+C 停止本实例。开发启动不执行 Git 操作。`IQC_PYTHON` 可指定已有解释器。
- 浏览器：`http://iqc.localhost:15241/supplier-quality?factory=huaxing`；手机视图：`http://iqc.localhost:15241/supplier-quality/mobile?factory=huaxing`。使用支持 `*.localhost` 回环解析的浏览器。端口 18241 为完整 FastAPI，13421 为该实例专属的受管 QC。不要把手机自己的 `localhost` 当作 Mac 的局域网地址。
- 登录本地账号 `admin`，初始随机密码保存在启动时打印的**文件路径**。主库、QC 库、IQC 附件和密码都在用户私有 `~/.local/share/nexus-iqc-dev/<工作区摘要>/`，不随源码迁移。启动器拒绝业务 `.env`，使用独立环境变量和回环绑定。真机验收另配设备信任的测试 HTTPS 反代，仅代理本测试栈，不转发到生产。

## 数据与权限

- 入口、静态资源、API 都在 `/api/supplier-quality/{factory}/`。服务端先验证 `rr_session`，并用集团厂区目录、QC 范围权限及有效 IAM 决策复核。嵌入 URL 绑定账号、会话、授权版本与厂区，客户端不能自选工作区授权。Web 需 `qc_inspection:read`；手机还需本厂 `order_write` 和 `result_write`；报告和另存照片需 `report_export`。模块不新增角色或自动授权。
- 每厂一个 `archive.sqlite3` 与内容寻址的原图、缩略图。建库记录厂区标识和 schema 版本；未知版本或归属不符不加载。华康 A/B/C/D 使用四个不同集团 ID。草稿、未发布照片及手机工作记录绑定登记员工；同厂有权人员可在 Web 查正式归档和当前版本所含图片。草稿不参与统计。没有正式记录删除接口。
- 发布记录、供方关联、评分及异常检索索引在同一事务提交；修订前置条件和幂等重放沿用手机契约。客户端的总分不作为统计依据。规则保留 `IQC-60-test-v1` 和旧表历史展示，不推定它是所有厂区已签发标准。
- 两端正式目录只统计仍关联来料的供方，更正误填名称不删除历史主档。近五笔已评来料按来料日、创建时间、记录 ID 依次倒序取样；更新顺序不改变同日并列记录的风险判断。
- 浏览器 IndexedDB 按账号和厂区保存工作稿与传输队列。已打开页面可离线录入；重新登录原账号、选择原厂区后恢复。本版本冷启动须经集团认证；不接受原开发凭证或免登录样例库。报告按现有手机工作稿生成，没有伪造历史签发件。

## 验证、迁移与将来部署

定向：`cd backend && .venv/bin/python -m pytest -q tests/test_supplier_quality.py tests/test_qc_department_gateway.py`。前端 `npm run test:unit`、`npm run typecheck:app`、`npm run typecheck:test`、`npm run build`；完整构建还须为 `shinobu-web`、`services/mainland-invoice` 分别 `npm ci`。

生产前，在**隔离副本**验证完整镜像、真实 IAM 授权矩阵、HTTPS/手机拍摄与系统分享、并发归档及恢复。后端镜像包含 `backend/app/services/iqc/{web,mobile}`；Nexus 前端与后端须成套升级。配置绝对路径 `IQC_ARCHIVE_DIR`，挂载可持久化且不能被静态服务器访问的私有卷；需要支持本机 SQLite 文件锁与 WAL，不支持多机共享写入同一库。未配置时不开放业务存储。

集团 PostgreSQL 没有本模块新增表，无需 IQC Alembic 升级。新厂库首次授权访问时事务创建 schema v1。历史独立库没有可信的集团厂区和员工映射，**不自动导入**，尤其不能按「华康」或同名供方推断分厂。需要迁移时先确认逐库归属和所有者、照片完整性、记录修订和历史评分快照，作离线副本演练并逐厂对账；歧义记录保留在原库。正式迁移、账号授权和上线各自另行批准。

现网部署可在本批完整 Compose 清单末尾叠加 [`deploy/supplier-quality.override.yml`](../../deploy/supplier-quality.override.yml)。仅 API 挂载预先核实的外部本机卷 `royal-regent-nexus_supplier-quality-archive`；`nocopy` 防止把镜像中的文件带入卷。首次启用先确认卷名、驱动、私有挂载和空卷来源；已有业务卷不能按新卷处理。保存部署前的完整配置，回退采用原配置与固定镜像，保留 IQC 卷，并将它纳入同一冻结点的备份和恢复演练。

回退时停止 IQC 新写入，保存同一时点的全部厂库（含未检查点的 WAL）与媒体，再切回配套镜像；不要删除卷或把旧库覆盖到已产生新业务的库。Git 回退与业务数据恢复分别处理。
