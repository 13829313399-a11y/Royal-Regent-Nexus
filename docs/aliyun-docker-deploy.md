# 阿里云 ECS 发布与恢复

## 更新已有生产环境

在服务器上找到**正在运行的 Compose 项目及最近一次有效发布回执**。从该项目的部署目录读取完整 Compose 文件顺序、环境文件、项目名、服务清单、固定镜像和挂载。基础文件是 `docker-compose.prod.yml`，服务器维护 `.deployment-prod-release.yml` 及后续按版本叠加的文件。检查时只记录文件名、镜像标识和校验结果，私有配置留在发布环境。仓库的通用更新脚本默认只传一个 Compose 文件，不能据此重建已有现网。 [基础服务定义](../docker-compose.prod.yml) · [通用脚本的默认参数](../deploy/update-from-github.sh)

已启用华康 C 裁床的现网须在第 2 步停写前及第 4 步开流前分别执行[裁床与订单下发检查](#华康-c-裁床与订单下发的发布检查)，任一步失败即停止本次切换。

1. **确认目标。** 核对现网 Git SHA、实际镜像、数据库 revision、服务健康与空间，锁定获准发布的目标 SHA。读取最近的服务器发布目录 `/opt/royal-regent/builds/<release>`、受限备份目录 `/opt/royal-regent/backups/<release>` 及当前生效清单。检查是否涉及迁移、IAM 开关、QC 私有库、文档作业、OnlyOffice 或 3D 连接器，根据实际变更确定停写范围。
2. **准备候选和回退。** 使用原部署组合生成固定镜像，保留旧镜像和组合。校验数据库和私有资产恢复材料，对目标迁移在隔离恢复副本上演练。`alembic -c alembic.ini heads` 在 `backend/` 中查看所选源码的迁移图末端。旧库身份处理见[助手迁移说明](assistant/MIGRATION_IDENTITY.md)和[纸箱迁移说明](business/carton-migration-identity.md)。
3. **公告、停写、冻结。** 构建和预检完成后进入既有公告流程。保存在线编辑，检查后台任务，进入维护并停下相关写入服务。对同一冻结点的 PostgreSQL、QC 私有库、文档及其他已挂载资产、私有运行配置创建可恢复备份并校验。保留原有卷、网络和连接器身份。
4. **安装并核验。** 按该版本发布方案实施迁移和切换。API 镜像调用 `qc_dossier_release.py start`。开启 QC dossier 时须已有对应准备标记、版本和结构，关闭时启动分支会执行 Alembic 升级。按当前现网组合保持单个正式 API，确认文档 worker 心跳、QC 服务及卷、Web 到 API 的 `/health`、实际 JS/CSS 资源、相应业务读接口和本次数据/权限对账后开放。 [容器入口](../Dockerfile.backend) · [QC 启动与准备](../backend/scripts/qc_dossier_release.py)
5. **开流或恢复。** 将 SHA、镜像、数据库 revision、配置清单、备份位置和复核结果写入发布回执。维护窗内失败时保留维护状态，按同一发布的回退清单恢复兼容镜像与原配置。开流后已有新业务写入时，先核对增量及兼容性，再决定回退或前向修复。数据恢复须有单独的恢复范围和核对依据。

`f504fb52` 的 IAM 发布可作为回执示例。2026-11-19 UTC 的记录使用 23 份 Compose 文件和两份环境文件，追加版本覆盖以固定 API、文档 worker、QC 和 Web 镜像，当次生产数据库为 `20261116_0195`。服务器批次为 `main-iam-f504fb521972`。下一次发布以届时实际运行组合为准。打印机和办公服务另有自己的网络、卷和运行身份。 [3D 交接与回退](../deploy/three-d-printing/README.md) · [在线文档](document-tools/online-documents.md)

### IAM 前端包验收与回退

通用更新脚本会在切换前从仅绑定本机的临时端口检查候选 Nginx 返回的页面。使用维护通知时，脚本保留当前通知的控制权，短暂开放 HTTP 复验，成功后才宣布发布完成。验证失败时重新关闭访问并记录原因。关闭维护通知时，脚本须先实测原 Web 的回退镜像，并核对原 Compose 路径和项目目录；实际部署使用多层配置时，请使用本批次完整的配置链。此模式下站点复验失败只会尝试恢复先前核验过的 Web。

生产前端构建须将 `VITE_IAM_IDENTITY_UI_ENABLED`、`VITE_POSITION_WORKBENCH_ENABLED`、`VITE_IAM_CONSOLIDATED_UI_ENABLED` 和 `VITE_IAM_STUDIO_ENABLED` 全部设为 `true`。在实际生效的 Compose 文件、环境文件和 CI 构建参数中核对这四项。Vite 在编译时选择界面，给已构建容器设置环境变量不能修复错误的包。后端开关按本次业务授权维护。

生产 Dockerfile 使用 BuildKit 只读检查最终静态目录，并把回执与启动检查装入 Nginx 镜像。标准镜像从第一次启动起就会复验成品。服务器若接收独立构建的压缩包，在切换前用宿主 Python 3.9+ 验证待发文件。脚本从 index.html 找到实际入口，核对四个管理菜单、人员和审计的路由导入、权限方案库的展示与查询分支、员工自助的全页模式，再核对相关组件文件。若菜单独立分包，还校验系统布局实际导入的菜单模块，并将两者的摘要写入回执。HTTP 模式只访问公开页面和脚本。 [验收工具](../deploy/check_iam_frontend.py)

```sh
# 按实际批次提供 ARCHIVE、WEB_ID 和最终站点 ORIGIN（含 http 或 https）。
guard=/opt/royal-regent/iam-web-release
python3 "$guard/check_iam_frontend.py" --archive "$ARCHIVE" --approve-dir "$guard/approved" > iam-candidate.txt
# 已构建的镜像也可用 --image "$IMAGE" 验收；检查过程中不会启动候选容器。
# Web 切换后、维护解除前，检查实际安装的所有回执文件。
python3 "$guard/check_iam_frontend.py" --container "$WEB_ID" > iam-installed.txt
cmp iam-candidate.txt iam-installed.txt
# 恢复访问后，从实际站点检查人员、办理大厅、方案库、审计和员工自助入口。
python3 "$guard/check_iam_frontend.py" --url "$ORIGIN" > iam-served.txt
cmp iam-candidate.txt iam-served.txt
```

将这些命令纳入遇错即停的发布脚本。宿主可用 `install -m 0755 deploy/99-verify-iam-web.sh "$guard/99-verify-iam-web.sh"` 和 `install -m 0644 deploy/check_iam_frontend.py "$guard/check_iam_frontend.py"` 安装门禁。创建该目录并限制为部署账号写入。在实际生效的 Web 服务中保留下列只读挂载及官方 Nginx entrypoint。候选通过审核后，工具按 index.html 的 SHA-256 原子生成一份文件校验回执。同一入口摘要重复批准须与先前已签发的全部文件摘要一致。每次容器启动都会按回执校验。 [Nginx 启动检查](../deploy/99-verify-iam-web.sh)

```yaml
services:
  web:
    volumes:
      - /opt/royal-regent/iam-web-release/99-verify-iam-web.sh:/docker-entrypoint.d/99-verify-iam-web.sh:ro
      - /opt/royal-regent/iam-web-release/approved:/run/rrn-iam-approved:ro
```

回退前保存本次已批准镜像、完整 Compose 组合及对应回执。在维护期复验拟回退的既有 Studio 镜像，核对指定镜像与回执后只切换 Web，再执行容器与站点检查。需要恢复历史兼容界面时，先取得该界面变更的明确授权，另行评审对应发布合同。不要通过删除挂载或手填摘要放行旧包。此流程不涉及数据库、授权来源或服务端写开关。

### 华康 C 裁床与订单下发的发布检查

对已启用华康 C 裁床的生产环境，每次替换 API、Web 或运行配置时执行下面两项检查。使用目标版本的[检查脚本](../backend/scripts/check_cutting_release.py)。以下 Bash 示例中的 `compose` 代表本次发布使用的完整 Compose 命令，包含项目名、受管环境文件和按顺序排列的所有配置层。保留设置 API 服务 `CUTTING_OPS_ENABLED=true` 的配置层。仓库默认关闭，其他环境按原审批范围启用。

**停写前**，在候选镜像和配置确定后核对最终渲染结果。如果缺少开关、值无效、被后续配置覆盖为关闭或启用了期间管理员验收模式，停止发布。恢复原受管配置层后重新检查。不要将完整配置输出到日志或文件。

```bash
set -eo pipefail
compose config --format json | python3 backend/scripts/check_cutting_release.py plan
```

**开流前**，在确认唯一运行的 API 已使用目标镜像且健康后，在该容器执行以下检查。失败时保持维护状态，核对镜像、配置及迁移回执，按原发布方案恢复。将两次检查的结论记入发布回执。

```bash
compose exec -T api python -B - live < backend/scripts/check_cutting_release.py
```

运行检查在 PostgreSQL 只读事务中核对订单台账、下发记录和七项裁床结构。用内存中的模拟岗位核对华康 C 可下发、只读岗位不可下发、华康 D 保留普通下发且没有裁床选项。实际员工仍需按有效任职复验。正式库不写入测试订单。

API 镜像构建时在独立内存库验证首次自动接单、同版本重发、华康 D 跨厂拒绝及向 PMC、仓库、啤机部的正常下发。Web 镜像构建时验证客户映射、切厂及下发界面。使用预构建镜像时核对对应版本的构建记录。单配置环境的 [GitHub 更新脚本](../deploy/update-from-github.sh) 自动执行上述发布检查，按原 API 状态保护已启用的环境。多配置现网须在本身的发布流程中执行这两步。

### 华康 C 裁床主管只读试点

GitHub PR 合并只确认源码进入主线。先按现有发布流程核对 Web 和 API 的发布回执、固定镜像和目标 SHA。业务排期 Excel 的单位选填包含前后端变更，验收时核对实际页面显示「单位选填」。试点账号仅查看现有业务。订单导入另行安排。

在正式 API 仍关闭裁床功能时，运维从现有部署目录按实际 Compose 组合运行以下命令。示例中的 `docker compose` 需沿用现网项目名、环境文件和全部 `-f` 参数。该命令在现有 API 容器中执行，只读 PostgreSQL 事务结束后回滚，输出迁移版本及结构检查结果。当前镜像的源码终点用于解释回执，拟发布版本的源码终点另在候选镜像上核对。

```sh
docker compose exec -T api python - <<'PY'
import json

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.core.config import settings
from app.db import engine
from app.models.customer_order_ledger import OrderLedgerDispatch, OrderLedgerLine
from app.services import cutting_ops, cutting_orders, cutting_reporting

if engine.dialect.name != "postgresql":
    raise SystemExit("Expected the production PostgreSQL dialect")

source_heads = sorted(ScriptDirectory.from_config(Config("alembic.ini")).get_heads())
with engine.connect() as connection:
    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
    database_heads = sorted(MigrationContext.configure(connection).get_current_heads())
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    ledger_ready = all(
        table.name in tables
        and set(table.columns.keys()) <= {column["name"] for column in inspector.get_columns(table.name)}
        for table in (OrderLedgerLine.__table__, OrderLedgerDispatch.__table__)
    )
    checks = {
        "foundation": cutting_ops.schema_ready(connection),
        "orders_and_published_plans": cutting_orders.schema_ready(connection) and ledger_ready,
        "daily_reports": cutting_reporting.schema_ready(connection),
    }
    connection.rollback()

print(json.dumps({
    "cutting_enabled": settings.cutting_ops_enabled,
    "source_heads": source_heads,
    "database_heads": database_heads,
    "checks": checks,
}, sort_keys=True))
if database_heads != source_heads or not all(checks.values()):
    raise SystemExit(1)
PY
```

- 发布前须校验备份及恢复材料。数据库版本与拟发布镜像不一致、结构缺失，或版本无法确认时，保持开关关闭，先在独立恢复副本演练迁移和回退。
- 在现行 IAM 授权模式下，核对指定华康 C 裁床主管的有效任职及「华康 C／生产部／`cutting_ops:read`」。首批仅授这项裁床权限。用实际岗位核对显式拒绝及其他任职带来的额外权限。开关对所有已有裁床授权的账号生效，启用前须核对影响范围。
- 发布版本、数据库结构和岗位权限确认后，在受管运行配置中设置 `CUTTING_OPS_ENABLED=true`，按现有发布流程重建 API 容器并复核。用试点账号读取同一笔订单台账、已发布排期和原日报，确认界面只显示「查看排期」「查看日报」。在恢复副本验证排期编辑、接单导入及日报提交均被接口拒绝，正式复验只读现有业务。
- 试点异常时，在受管配置中关闭开关、恢复 API 并确认入口停用。保留原有订单和日报，记录发布 SHA、迁移版本、岗位范围和复验结果。

## 首次安装独立的新实例

以下基础配置用于没有既有数据卷和服务器覆盖配置的新实例。

### ECS 和网络

在 ECS 安全组入方向放行：

- `22/tcp`：SSH 登录。
- `80/tcp`：HTTP 访问。
- `443/tcp`：后续配置 HTTPS 时使用。

服务器建议使用 Ubuntu 22.04/24.04 或 Alibaba Cloud Linux 3。下面命令以 Ubuntu 为例。

### Docker

```bash
sudo apt update
sudo apt install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
docker --version
docker compose version
```

如果执行了 `usermod`，重新登录 SSH 后再继续。

### 获取代码

为新实例选择已批准的源码版本。服务器通过授权的只读凭据获取私有仓库。

首次部署时，在服务器上执行：

```bash
sudo mkdir -p /opt/royal-regent
sudo chown "$USER":"$USER" /opt/royal-regent
cd /opt/royal-regent
git clone https://github.com/13829313399-a11y/Royal-Regent-Nexus.git royal-regent-nexus
cd royal-regent-nexus
```

如果仓库是私有仓库，先在服务器生成 SSH key，把公钥加到 GitHub，再把上面的 clone 地址换成 SSH 地址：

```bash
ssh-keygen -t ed25519 -C "aliyun-royal-regent"
cat ~/.ssh/id_ed25519.pub
git clone git@github.com:13829313399-a11y/Royal-Regent-Nexus.git royal-regent-nexus
```

服务器部署目录不要手动改源码，否则后续 `git pull --ff-only` 会因为本地脏文件而停止。

### 配置新环境

```bash
cp .env.production.example .env.production
nano .env.production
```

必须修改 `POSTGRES_PASSWORD`，并同步修改 `DATABASE_URL` 里的密码。密码里如果包含 `@`、`:`、`/` 等 URL 特殊字符，需要做 URL 编码。环境文件仅限部署账号读取。

### 首次启动与检查

在部署目录准备好 `.env.production`、对应数据库、持久卷及确实需要的子服务后运行。镜像初始化可能执行迁移。需要 QC dossier 的新实例先按该功能的准备流程处理。 [QC 包装说明](business/qc-complete-records.md)

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
docker compose --env-file .env.production -f docker-compose.prod.yml ps
curl -f http://127.0.0.1/health
```

首个受管域名在公网入口配置 HTTPS。检查页面、静态脚本、API 代理和 worker 心跳。按实例启用的功能，用自建文档完成提交、处理、下载和重新打开。容器日志按 `10 MB × 5` 轮转。API 和 Nginx 耗时字段可帮助区分服务处理和下游传输。

### 移动验货上线验收

[2026-11-24 公司交接：仅 QC 候选的构建、基线核对、切换与现场验收](../deploy/qc-mobile-20261124/README.md)。

启用时，在受管 `.env.production` 中设置 `QC_MOBILE_PUBLIC_ORIGIN` 为验货台和员工手机共用的固定 HTTPS 地址（443，不含路径）。可以使用域名；只有固定公网 IPv4 时也可配置 `https://<固定公网IPv4>`，证书须受员工手机信任并在 `iPAddress` SAN 中包含该 IP。确认 443 入口在客户端不发送域名 SNI 时也会提供正确的证书链，并实测证书自动续期和加载。不能使用局域网地址或 5298。

生产由已存在的 Web 代理把 `/api/qc-mobile/` 原样转发到正式 API，不另启局域网监听。外层 HTTPS 入口须保留正式 `Host`，原样转发 `Origin`、`Cookie` 和 `Set-Cookie`，不能缓存该前缀、覆盖错误状态或把路径回退到主站 `index.html`。外层负责证书自动续期和 HTTP 到 HTTPS 的跳转。保持受管的单正式 API 和 QC 持久卷；在设计验证共享状态前，不给手机入口挂接各自使用独立配对库的 API 副本。

历史实例若尚未全站切换 `APP_ENV=production`，在正式 API 上设置 `QC_MOBILE_REQUIRE_HTTPS=true` 可单独启用移动验货的正式来源检查、服务就绪检查和 Secure Cookie，桌面验货台须从配置的 HTTPS 地址打开。全局生产模式下不能用该开关关闭这些保护。

上线或变更域名、证书、代理和发布镜像时，将以下检查纳入启用移动验货的门禁。维护态主动封闭业务接口；在既有短时探测窗口内执行检查，失败则恢复维护状态，修好后再开放。

```bash
# 从员工使用的网络探测；替换为实际固定域名。
python3 deploy/check_qc_mobile.py --url https://qc.company.example
```

脚本校验 HTTPS 证书和真实响应，检查就绪接口、手机 HTML 和脚本、无会话保护，并发送一个永远不能换取会话的空票据来确认 TLS 代理后的来源校验。无需账号，不生成真实二维码，不写验货记录。失败退出非零；部署时将它接到实际运行的服务器发布流程，日常把相同探测接到公司告警（从厂区网络运行，同时监控证书有效期与续期）。仅检查站点 `/health` 不算移动验货通过。

首次开放前，还须用实际岗位账号在 iPhone Safari 和 Android Chrome 上从各投入使用的厂区网络实扫：新码进入任务列表、用指定测试单验证暂存与恢复联网后的同步、过期码提示重新扫码。移动数据或 VPN 只有在公司明确支持时才列入验收。短时断网时，已打开并加载过任务的手机可以先保存草稿；首次扫码需要能访问服务器。不能访问时先保留手机草稿、不要清理浏览器数据，并按现场约定切回电脑验货台或联系 IT。

## 单一基础 Compose 的维护

只使用基础 Compose 的独立环境可以参考 `deploy/update-from-github.sh`。脚本校验工作区和健康状态，只接受快进，保存数据库备份与校验和，按迁移变更选择切换路径。`APP_DIR`、`BACKUP_ROOT`、`HEALTH_TIMEOUT_SECONDS` 和 `NOTICE_SECONDS` 由该实例维护。保留异地备份与恢复验证记录。 [脚本及参数](../deploy/update-from-github.sh)

## 退役后重建空环境

仅当目标容器、卷和旧部署目录已明确获准弃置，且所需备份已可恢复时，才使用重置工具。此脚本会删除目标 Compose 数据卷（含 PostgreSQL）、旧部署目录并重新克隆。先核实目标目录、Compose 项目和保留的数据，按脚本的确认参数单独执行。 [重置工具](../deploy/reset-server-deploy.sh)

## 维护公告和恢复

新版网站在所有应用页面显示维护公告，包含登录页。默认停机前 5 分钟弹窗提醒保存；收起后仍显示倒计时横幅。倒计时到零只显示等待更新，真正暂停业务由发布流程显式进入维护。页面在维护期间保留原有输入，恢复后由用户确认刷新，避免直接丢失未保存内容。公告每 10 秒检查一次，切回页面或恢复联网时立即检查。

公告不依赖业务 API 或数据库。Web 需要保留 `docker-compose.prod.yml` 中的只读挂载：主机 `.deployment-notice` 目录到 `/var/run/rrn-notice`。`DEPLOYMENT_NOTICE_DIR` 可指定主机目录，Compose 与公告命令必须指向同一目录。服务器只需 Python 3 标准库。Nginx 在维护期间对业务页面和 API 返回 503，状态公告、独立维护页面及健康检查继续提供；不要直接停止 Web，否则新访问者无法获取维护页。

`deploy/update-from-github.sh` 在完成构建后才发布公告，默认等待 `NOTICE_SECONDS=300` 秒；检查公告确实由当前 Web 提供，再开启维护并切换容器。开始前失败会撤销公告，切换后失败会保留维护状态，健康与备份检查通过后才公布恢复。生产使用服务器自有发布配置 `.deployment-prod-release.yml` 的流程，仍必须遵循其备份、迁移、worker 与单 API 约束，把以下步骤接入实际切换位置；不要用通用脚本替代已验证的发布方案。

手动发布流程的控制命令（在服务器项目目录执行）：

```bash
# 先完成备份、构建和发布前检查，再通知用户。
notice_id=$(python3 deploy/maintenance_notice.py start --seconds 300)
sleep 300
python3 deploy/maintenance_notice.py maintenance --id "$notice_id"

# 按原有发布方案切换，并验证 API、Web、worker 和静态资源。
# 确认已恢复后才撤销业务暂停，并给在线用户恢复提示。
python3 deploy/maintenance_notice.py complete --id "$notice_id"
```

开始切换前取消部署，可执行 `python3 deploy/maintenance_notice.py cancel --id "$notice_id"`；进入维护后不能用取消绕过恢复验证。故障时执行 `fail --id "$notice_id"` 会保留维护和暂停状态，完成原有恢复／回滚检查后再执行 `complete`。旧公告 ID 无权改动下一次发布，重复部署也不能覆盖正在进行的公告。公告只填写对用户公开的说明，不放凭据、服务器地址或诊断详情。

首次安装时旧 Web 和旧页面没有这项能力，需要先安装新版 Web 与公告目录挂载。通用脚本仅首次引导可显式使用 `MAINTENANCE_NOTICE_ENABLED=0`；它不会声称旧用户已收到提醒。此后恢复默认开启，用户加载过新版页面后才会收到未来的倒计时。外层代理／CDN 必须禁用 `/deployment-status.json` 缓存并透传 503，不应把维护页改写成业务请求成功。首次生产接入要验收两个不同账号、不同页面的同步提醒及失败恢复；本地测试不代表已在服务器启用。
