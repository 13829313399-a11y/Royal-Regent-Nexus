# 3D 打印离线交付与后续现场执行

<a id="fleet-28"></a>
## 27、28 号机扩容

华康 A 河源站点支持 1～28 号机。完整健康报告兼容 11、16、18、26 和 28 台，必须覆盖当前登记的连续机号。初始种子仍为 11 台。沿用现有业务表、工厂权限和编号起点。

1. 逐台核对机号、屏幕地址、两轮现场证书和网卡地址。按需追加并批准两台缺少的单机 /32 路由。核对云端路由、证书指纹、凭据登录、唯一序列号和非保留状态帧。保留 1～26 号的稳定身份、连接、凭据和所有原路由。
2. 备份并校验原发布、业务与私有配置。先发布兼容 26 台和 28 台的版本，包含网络采集器、云端守护和每日归档。原 26 台恢复回传后，在同一事务登记两台禁用的 cloud-observer，保持采集、自动记录和硬件控制关闭。更新网络清单，核对完整的 28 台报告。
3. 全站健康且原机台上报正常后，在同一事务开启 27、28 号机的只读观察和自动生产记录，将计费设置中机器数量改为 28。仅新记录按 28 台分摊人工。保留历史及在制任务的计费快照和其他费率。稼动率分母沿用计费设置中的机台数。保留同日同机同产品手工单的关联规则，不重复建单或扣料。保持硬件控制关闭。
4. 核实 28 份租约、真实上报、页面卡片、机台详情与旧单成本。更新现场守护，保留原处置记录与冷却时间。验证归档预检。自动结算和断线恢复按实际任务与现场证据另验。
5. 收到首份 28 台报告后保留兼容版本。异常时先隔离受影响新机的自动记录和采集，保留业务数据及审计，核实原因后向前修复。禁止降级至只识别 26 台报告的程序或截断守护状态。

## 19 至 26 号机扩容（历史）

当时河源站点支持 1～26 号机。初始种子仍为 11 台。站点健康报告必须为连续完整的 11、16、18 或 26 台，并与数据库的实际机台清单相符。扩容沿用现有业务表与工厂权限。

1. 以现场编号、两次现场证书、局域网地址与 MAC、云端证书、独立凭据登录和对应序列号的实时上报交叉核对每一台。只为缺少路由的新机追加所需的 /32，核对发布、审批和云端实际路由。保留 1～18 号机的 ID、凭据引用和连接配置。
2. 备份业务表、连接、清单、凭据和当前发布配置，验证可读取。先发布兼容原清单的 API、连接器和状态采集器，核实原 18 台恢复上报。新机从首次登记起即用禁用的 `cloud-observer`，不交给旧 Edge。采集、自动记录和硬件控制均保持关闭。
3. 更新完整清单，收到新鲜且全部通过的 26 台网络报告后，在同一事务开启新机状态观察和自动生产记录，设置机台数为 26。保留 `THREE_D_RECORD_NUMBERING_SINCE` 和其他费率。新记录按 26 台分摊每日人工，历史记录和已开始的任务沿用创建时的成本快照。稼动率按当前机台总数计算。
4. 核对每台的租约、实时上报时间、机台卡片、任务和回执。仅以真实运行到完成的同一任务核验唯一自动记录。用新清单重新配对现场守护任务。
5. 首份 26 台报告入库后，旧 API 无法解析新报告。保留兼容 26 台的服务，异常时先停受影响新增机的自动记录和采集，保留新业务和审计，核实后向前修复。不要覆盖历史记录或直接回切旧镜像。

## 17、18 号机扩容（历史）

当时的源码支持 1～18 号机；网络健康报告兼容完整的 11、16、18 台清单，并继续与数据库的实际机台清单核对。扩容到 18 台后，旧 16 台报告不能证明全站健康。默认种子仍为 11 台，应用启动不会自动扩容生产设备。

新增机器须先核对现场编号、IP、独立证书和 MQTT 身份，再备份当前配置，通过独立凭据引用新增连接。原有 1～16 号机的稳定 ID、凭据引用、历史记录和 `THREE_D_RECORD_NUMBERING_SINCE` 保持原值。现场 `extend-printer-routes.ps1` 支持只追加 17、18 号机的 `/32` 路由，并保留原路由、记录变更前后状态、拒绝错误网关及并发变更；路由发布后仍需核对云端批准、证书、登录和实时上报。

先部署支持 18 台的 API 和 Connector，确认原 16 台恢复上报。登记新增机台并将连接保持禁用，随后更新完整网络清单，等 API 收到新鲜的 18 台健康报告，再为新增机台启用 `cloud-observer` 和独立的自动记录开关。验收时核对实机上报时间、机台卡片和详情，并用同一台机器的同一个任务关联早期 RUNNING、FINISH 和唯一一张 `run_status=succeeded` 的自动生产记录。下述 16 台切换记录保留了扩容前的生产基线。

## 16 台生产切换与重编号边界

已确认目标清单为 16 台：旧 1～5 号保持编号，旧 6～11 号依次成为新 9～14 号；新设备使用 6、7、8、15、16 号。2 号的地址也有变化。实际地址、现场报告和凭据保留在仓库外的受控目录。

采集 API、Connector Worker、Bambu Adapter、分析与汇总、资源验证、现场 Windows 脚本和连接准备工具支持 1～16 号；完整站点拓扑与报告兼容旧 11 台及新 16 台。报告必须覆盖数据库设置与已初始化设备的完整机台清单。扩容后，旧 11 台报告不能继续显示全站健康，也不能通过幂等重试绕过检查。默认种子仍是原 11 台，避免应用重启自行改变现有业务设备。

**生产 16 台切换已验收。** 当前 16 台均保持 cloud-observer，记录开关开启，硬件控制关闭。当前屏幕码、证书、MQTT 登录及完整状态均已核对；两次持久采集快照间隔约 90 秒，16 台观察时间全部推进，第二次最大延迟 2.58 秒。生产登录、每日记录、机器状态及 16 号机详情已用真实浏览器验证，刷新后无控制台 warning/error；网页出现新 6、7、15 号自动记录。未发送暂停、恢复或打印命令，也未为本次恢复更改打印机模式、固件或重启现场网关。当前结果不等于长期无人值守验收。

业务以 **2026-10-29** 为新编号起点。此前日期记录保留原样；当天 7 条自动记录与 75,657 条遥测按稳定设备身份改号，业务 ID、金额与库存核对保持。`THREE_D_RECORD_NUMBERING_SINCE=2026-10-29` 限制同机号自动匹配、回填与结单，旧设备任务键不会变成新设备重复记录。当前机台运行统计与保养累计同样排除边界前的旧编号记录和遥测，可用率按实际有效统计窗口计算。前端“机台适配与保养”文案为 1～16。切换前有完整 PostgreSQL、资产及私有配置备份；隔离 PostgreSQL 恢复了全部业务表和当天遥测并成功演练，历史原始遥测包含在完整归档中，但未在演练库恢复。

当前 API/Web 镜像分别为 `royal-regent-api:three-d-stats16-20261029`、`royal-regent-web:three-d-stats16-20261029`，Connector 镜像为 `rr-three-d-connector:fleet16-20261029`。API 发布需沿用原 `.env.production`、`docker-compose.prod.yml`、`.deployment-prod-release.yml` 与 `.deployment-three-d-fleet16.yml`；Connector 使用原 `compose.yml` 与 `compose.fleet16.yml`。本次源码已合入主分支；后续发布仍须使用包含 16 台能力的已验证镜像，不能漏掉覆盖文件而退回旧限制。即使镜像不再需要临时覆盖，也必须继续配置 `THREE_D_RECORD_NUMBERING_SINCE=2026-10-29`，否则旧编号记录会重新参与自动匹配与当前统计。网络清单、健康脚本已同步到 16 台，定时器正常。证据见 `D:/RR/deliverables/three-d-fleet-16-readiness-20261028/fleet16-acceptance-20261029`，服务器受限备份在 `/opt/royal-regent/three-d/private/fleet16-20261029`。本地开发连接保持关闭，未迁移本地业务库。下方旧 11 台部署资料仅为历史基线。

本次停写切换曾造成约三分钟登录 HTTP 502，API 恢复后已实际登录成功。切换后已有新记录，回退必须先对账新增业务，不能直接用旧备份覆盖活跃库。

重编号必须保持物理设备的 `printer_id`、任务标识及 `credential_ref` 关联。凭据引用不是机台号：例如新 9 号继续使用原 6 号的引用。16 台现场 CSV 必须提供明确、唯一的 `credential_ref`；Windows 报告与 `tailscale_doctor.py` 保留该值，`prepare_connections.py` 拒绝覆盖既有设备的不同凭据引用。不要将新 CSV 直接套到旧机号数据库，也不要先按编号复制或改名密钥文件。

`network/collect-studio-devices.ps1` 可在现场当前 Windows 用户下定向读取 Bambu Studio 正式版/Beta 的已保存配置。默认只匹配新 6、7、8、15、16 号的 IP，兼容明文与 FNV-1a/MT19937 混淆的 `user_access_dev_ip`，按设备 SN 优先取 `user_access_code`，再取 `access_code`。缺失映射、凭据或存在冲突时报告未知，不按列表顺序猜设备，不提取账号 token、完整配置、日志或其他用户资料。非标准路径可显式传 `-ConfigPath`，不会递归扫描磁盘。

采集器兼容 Windows 版配置 JSON 后的标准 `# MD5 checksum` 行，仅去除格式匹配的末尾校验行，不忽略其他尾部内容，也不宣称验证过校验和。报告通过 `collector_version`、`read_stage`、`issue_code` 和映射计数区分文件不可读、解析失败、没有 IP 映射及目标未匹配；不包含可能泄露原始配置的异常文本。配置未成功解析时，不能把结果解释成“软件没有保存新机资料”。

默认只读当前配置和已存在的目标 TCP 连接。若现场配置没有 IP 映射，可显式加 `-DiscoverCertificates`：只向所选机台 IP 做有超时的 TLS 握手，先用 8883，失败时回退到 990，从证书 CN 取得候选 SN，再精确匹配本用户配置中的访问码。`-ProbeTimeoutMs` 默认为每阶段 3000 毫秒；`-CertificatePorts` 可显式指定最多两个端口。探测不发送应用数据、MQTT 登录、FTP 命令或访问码，不更改防火墙、LAN 模式或 Studio。CSV 可带 `observed_cert_sha256`，与此前现场观察不一致时拒绝导出该机；没有历史指纹的首次观察保留待核对状态。SN 大小写、缓存身份/密码冲突及同一 SN 对应多个目标 IP 都须严格检查。

报告不含 SN/访问码，仅包含处理阶段、各配置访问码条目数量、探测状态和证书指纹；匹配资料使用随包收件公钥加密落盘，解密私钥必须留在维护端仓库外的受限目录。返回 `collection-report.json` 和存在时的 `device-secrets.encrypted.json`，不需要原始 Studio 配置。证书名称、历史指纹匹配或缓存资料都不证明物理身份、密码有效性或 MQTT 登录成功。缺少可读证书或保存的访问码时仍需现场补齐，不会从网络获取密码。源码支持用隔离 Windows PowerShell 配置、混淆 IP 固定向量、真实本地 TLS 端点、冲突与解密回读验证；不能替代现场设备验证。

`network/extend-printer-routes.ps1` 用于在已登录的正确现场网关上补路由，默认 `Plan`；`Apply` 只合并所给 CSV 的私网 IPv4 `/32`，保留原有 IPv4/IPv6 路由，不更改登录、无人值守或防火墙设置。`-ExpectedGatewayIP` 必须与当前 Tailscale 身份一致，写入前再次检查原路由未变化，先保存 `route-change.json` 再执行并回读核对。显式 `Rollback -RestoreFile <该次报告>` 只移除该次新增且属于当前 CSV 的路由，保留后续新增的其他路由。发布路由不等于云端可达；按 [Tailscale Windows 配置说明](https://tailscale.com/docs/features/subnet-routers/how-to/setup?tab=windows) 核对管理台是否启用新增路由及访问规则，再从实际 Connector 网络验证。

执行顺序：

1. 现场按完整 CSV 运行 `windows-site.ps1 -Action Inspect`，逐台核对物理身份，取得新证书并补齐新机凭据。Inspect 只检测 TCP/TLS，不登录 MQTT。
2. 对目标库和受限配置备份，在恢复副本中生成重编号预览。生产记录、排期、维修、遥测、汇总及操作资源都可能按 `machine_no` 关联；必须核对历史编号展示口径、开放任务、旧 Edge 写入端以及按机号配置的控制白名单，不能只改设备表。本次按用户决定保留 2026-10-29 之前的编号，只修正当天自动记录及设备遥测，后续迁移须显式决定自己的业务边界。新设备不得继承旧编号的控制许可。
3. 在独立切换窗口对账后再应用编号、设备行和机台数量，更新地址、证书、网络清单及必要主机路由。控制权限保持关闭；新设备仅在身份、凭据和网络验证成功后启用观察。自动记账仍受每台独立开关约束。
4. 验收 16 台完整探测、新鲜遥测、机台卡片与历史归属，确认金额、库存、历史记录 ID 和业务总量保持。失败时停止本次新增采集并按同批备份恢复配置/数据；已有新记录时先对账，不能直接覆盖回旧库。

## 持续验收边界

云端 `rr-three-d-fleet16-soak.timer` 每分钟采样一次，由 PostgreSQL 强制只读事务获取必要状态和记录投影，另检查公共健康接口。采样脚本及脱敏状态位于 `/opt/royal-regent/three-d/private/fleet16-soak`，不读取打印机密码、序列号或原始任务名称。应用中的本聊天定时回查每 30 分钟通过只允许读取单个状态文件的 SSH 密钥拉取证据，状态不变时保持安静。

稳定性以连续 24 小时、完整 16 台、设备观测不超过 30 秒、采样间隔不超过 100 秒为通过条件。设备断线和采样缺口重置连续窗口，自然恢复另行留证，不人为断网。生产周期要求每台稳定设备身份在本轮采样期内出现早期 RUNNING（进度不超过 5%），随后有同一任务的 FINISH、唯一对应且已成功结单的自动记录。只看到原有任务即将结束、开机在线、记录已创建或计时器已启动都不算完整周期通过。

当前 24 小时稳定性和全部 16 台真实周期仍在验证中。证据在 `D:/RR/deliverables/three-d-fleet-16-readiness-20261028/closeout-20261029`；只读拉取入口为 `D:/RR/private-three-d/fleet16-soak/fetch-status.py`。全部条件完成后暂停应用定时回查；云端采样与只读密钥的停用按运维收尾执行。没有执行硬件控制或主动断网测试。

## 此前 11 台部署基线

云端应用和独立 Connector 已部署，Windows 现场网关已加入同一 Tailscale 网络，11 条打印机主机路由已生效。现场执行包位于本机 `D:/RR/3D现场配置包`。云端服务目录为 `/opt/royal-regent/three-d`；云端实测 11 台 TCP/TLS 均通过，证书与现场报告一致。1～11 号机均已启用 `cloud-observer` 只读接入，持续接收真实 MQTT 状态；本地开发连接仍禁用。旧程序及 Bambu Studio 可以继续运行，打印控制权未移交。

当前 Windows 接入使用 `network/windows-site.ps1`：Install 安装、Login 登录并启用无人值守、Routes 合并发布打印机主机路由、Inspect 读取网卡与 TCP/TLS 结果。Inspect 不登录 MQTT、不发送打印命令。`network/tailscale_doctor.py` 在云端检测真实 Tailscale 路由和设备 TLS，不要求 Windows 提供 Linux nftables 文件；缺少公网暴露证据保持 unknown，不冒充检查通过，也不再当作网络不通。明确 unsafe、实际探测失败或报告过期仍产生异常状态。

当现场 Studio 可访问设备但云端 TCP 超时时，Inspect 可加 `-IncludeGatewayDiagnostics`，在同一个报告中补充 Tailscale 非敏感偏好字段、逐台选路、目标邻居状态、IPv4 接口及防火墙概要。读取失败保留为 unavailable，不按 false 推断；接口 forwarding 状态只是证据，不能单独判定 Windows 用户态子网转发故障。报告使用明确字段白名单，不导出完整 prefs/netmap、私钥、账号凭据、MAC 地址或其他应用规则，也不修改网络设置。

当屏幕确认 IP 已变化时，可用 `network/rediscover-printer-addresses.ps1` 重新定位已知设备。它要求正确的现场 Tailscale 身份、唯一连接中的私网 `/24` 网卡及直接连接路由；绑定该源地址和网卡，最多四个并发，只对该网段的可用主机地址探测 TCP 8883/TLS。完整 SHA-256 证书指纹与仓库外清单精确匹配后才报告当前 IP，并保持原 `machine_no`/`credential_ref`；未知证书只计数，同一指纹出现在多个地址时标记 ambiguous，不按顺序、证书名称或旧 IP 猜身份。工具不读取访问码、不发送 MQTT 或打印命令、不修改路由/防火墙/设备设置。结果仍须审核后才能更新网络清单、批准路由及验证 MQTT；报告匹配完成不等于生产切换完成。

`prepare_connections.py --printers <CSV>` 幂等补齐禁用的设备连接，保留已有配置；`--network-config <JSON>` 用现场报告配置更新禁用设备的地址与证书，不转移设备所有权。`rr-three-d-network.timer` 每 30 秒进行不登录 MQTT 的网络检测并回传 API。Tailscale 探测超时为 10 秒以适应 DERP 中继，systemd 服务总超时为 75 秒；主机 Python 3.10 使用 `timezone.utc`。

`enable_observer.py --machine 2` 使用后端环境将单台已有连接启用为只读模式，重复执行不会重置会话。该模式保存状态与温度，不写生产记录也不处理库存，并把该连接的记录开关置为关闭；显式对账、控制命令创建/领取/下发也不会在该模式执行。旧 Edge 上报不会覆盖云端观测值。断线只使状态过期，不改变已有生产任务。只读接入不要求停止旧程序或修改现场防火墙；旧版单机断开工具不用于此流程。下方单机切换步骤用于真正移交生产控制权。

## 记录开关与设备控制相互独立

自动生产记录不再要求 `cloud-connector` 归属。连接上的 `record_reconcile_enabled` 单独决定该机台能否建记录与结算完成状态，而暂停/恢复等硬件控制仍然只允许 `cloud-connector`。迁移 `20260917_0117` 把已有连接置为开启，因此旧写入端已停止的现场无需再做一次移交就能恢复自动记录；`enable_observer.py` 切换观察模式时会把该开关显式关闭，需要记录时再单独开启。

```powershell
# 计划（默认只读，不改动任何数据）
backend/.venv/Scripts/python.exe deploy/three-d-printing/record_switch.py on
# 只开某一台
backend/.venv/Scripts/python.exe deploy/three-d-printing/record_switch.py on --machine 3 --execute
# 单台回退为不记录
backend/.venv/Scripts/python.exe deploy/three-d-printing/record_switch.py off --machine 3 --execute
```

`THREE_D_RECONCILE_SINCE` 是可选的上线护栏：设置后，只有该时刻之后观测到的运行才会建记录，避免开启开关时把此前只观测、未记录的历史一次性补进台账。默认不设（即不限制），应由开启方显式给出取值。记录结算需要的扫描间隔与静默窗口由 `THREE_D_RECONCILIATION_SWEEP_SECONDS`、`THREE_D_RECONCILIATION_TERMINAL_GRACE_SECONDS`、`THREE_D_RECONCILIATION_STALE_OPEN_SECONDS` 控制。

## 工具和默认行为

| 工具 | 默认行为 | 写操作门槛 |
|---|---|---|
| `recovery.py backup` | 生成新批次，校验数据库和所有资产 | 停止写入声明；目标必须不存在 |
| `recovery.py verify` | 只读校验哈希、资产清单和 SQLite 完整性 | 无 |
| `recovery.py restore` | 恢复到全新目录并校验 | 拒绝覆盖已有目录；不切换应用 |
| `cutover.py` | 生成单台打印机归属计划 | `--execute`、停写声明、操作者、原因、30分钟内校验通过的备份 |
| `retention.py` | 预览已到 72 小时的完整上报 | `--execute` 单次处理最多 500 条。API 后台按机台持续处理，保留任务标识、异常、统计时钟和重试凭据 |
| `network/windows-tailscale-plan.ps1` | 为完整 11/16 台清单生成逐机主机路由审核计划 | 不包含执行网络修改的入口 |

完整报文按服务端接收时间滚动保留 72 小时。稳定状态下每分钟留一个进度和温度样本，任务、状态和异常变化另存。普通帧到期后仅保留统计用的状态、时间和重试校验值。升级前已保存的事件保留原有结构化字段。长期任务记录保留任务标识、文件名、起止时间和业务数量。

### PostgreSQL 遥测压缩

已保留的旧版完整事件另见[历史事件分块](#历史事件分块)。时点包与历史事件块不可互相替代。

主库 Alembic 版本和 QC 启动凭据不变。可选附表由 [独立元数据](../../backend/app/services/three_d_pack_schema.py) 管理，版本 `rr-three-d-packs-v1`。只在已经验证的 PostgreSQL 实例上通过 `pack_schema.py` 预检，`--execute` 安装空表。它不会改动现有事件表。首次安装前备份全部 3D 表、附件和发布输入。使用按表导出时须同时保存并先恢复审计触发器的依赖函数 `public.reject_three_d_printing_audit_mutation()`。在空库验证数据、约束、索引与两个审计触发器。

先安装附表，再发布能读写压缩数据的 API，启用 `THREE_D_REQUIRE_PACKS=1`，确保所有读写进程都已更新，最后开启采集器批量模式。未安装的普通开发环境和 SQLite 沿用单帧布局。API 启动校验表版本、列、类型、约束和索引。关闭采集器批量开关后，API 仍须读取已存的压缩数据。有数据后不得直接退回只读旧表的 API。

后续短停维护须先完成预告。在采集接口仍可写、原租约有效时优雅停止只读采集器，并检查尾批已提交、无 `event_upload_failed`。先封闭 API 会使仍在内存的尾批收到 503。若排空失败，先恢复采集并核对任务边界，再决定是否继续切换。在 API 兼容性、压缩块读取和业务表校验通过后开放接口，最后恢复采集并逐台核对有效任务、文件和告警。维护间隔按实际观测保留，不补造读数。

后续备份需同时覆盖 `three_d_printing_telemetry_packs` 及其序列和索引。旧时点表仍用于兼容历史查询和非标准标识，不可移除。空间回收前按机台核对源记录和已存时点，检查尚未完成的事务。绝不能依据统计估算或仅华康 A 的筛选结果判定整张表为空。

对 PostgreSQL 16 的 `public` 模式，在安装附表之后、批量迁移之前执行 [tune_pack_ids.sql](tune_pack_ids.sql)。它只把新 GIN 索引的待合并列表触发值设为 128 KiB。较大的待合并列表会让查重查询在小表阶段改用全表扫描。已有待合并项时可在低负载时执行 `SELECT pg_catalog.gin_clean_pending_list('public.ix_3d_pack_ids'::regclass)`，用实际批量大小核对 `ids && uuid[]` 查询计划、上报延迟和写入耗时。不要全局关闭顺序扫描。临时调整的旧表自动清理阈值在维护结束前恢复原值。

历史普通时点迁移使用 `archive_clocks.py --begin YYYY-MM-DD --end YYYY-MM-DD --first 1 --last 18`。日期按 UTC 左闭右开，且必须在 72 小时保留期之外。默认执行完整事务后回滚，仍会产生 WAL 和序列消耗，先在隔离库演练。核验后加 `--execute` 执行。按机台和时间窗分批，默认 6 小时。每批对比完整七列的双向差集、校验和、原记录数量和压缩后数量，任何差异都会回滚该批。已完成批次可安全重跑。非标准 UUID 和非普通状态留在原表。手工执行 `retention.py` 的 500 条总预算包含已到期的压缩帧。

### 历史事件分块

仅用于华康 A 的 PostgreSQL 16。首次建档使用下述一次性迁移，后续增量使用每日滚动冷压缩。业务时间、计时阈值、成本、库存、生产记录、审核和采集协议不变。七天按任务起点倒推，同时检查观测和接收时间。仅处理有完整原校验值的普通 v3 留存行。异常、非规范标识、近期、直接引用、机台最近 100 条以及小分组继续存入原结构。72 小时原始帧保留规则独立运行。压缩可恢复迁移时存在的全部 18 列，无法生成早期保留策略已经移除的原始字段。

[事件块](../../backend/app/services/three_d_event_archive.py)按厂区、连接器、设备、会话、状态和 UTC 小时分组。Zstandard 压缩顺序固定的行数组，保留原字符串、时间精度和稀疏序列。逐块校验 SHA-256 和统计投影。重试读原事件的 `_sha256`，查重按实际序列号。SQL 统计须经 `statistical_frames(db,...)`，完整回放用 `replay_three_d_runs.py` 并限制时间窗口。直接查询热表或只导出该表的 CSV 无法覆盖全部历史。

1. 备份全部 3D 表、序列、触发器函数、附件、部署输入和镜像基线，隔离恢复并演练切换及逆切。预留原表、影子表、临时索引、WAL 和回滚所需空间。检查新旧 API、硬件控制关闭、正常上报及同一版本的评审证据。
2. [迁移工具](event_migration.py)用专用连接执行，命令行入口从 `RR3D_MIGRATION_DSN` 读取连接串。除 `status` 外均需 `--execute`。工具不自动切换或回收。依次运行 `start`、`build`、`sync`，后两步可按阶段续跑。生产执行通过 `run(..., permit=...)` 在小事务间检查负载、余量和上报新鲜度。迁移中禁止表重写、截断、绕过触发器、变更表结构或并行维护。每批核对热行和解压后的原行，核对主键映射，再提交进度。出现冷行改写、文件节点变化或投影差异时保持原表在线并重新评估。
3. 核对每台源数据与热表、冷表的条数和标识指纹，单列待同步队列。预告至少 5 分钟，趁原 API 可写排空采集器，再进入维护，停止旧 API 写入。用同一连接持有会话级保留任务锁 `531603702`，完成最后的 `sync` 和 `switch`。核对库存外键、序列防重、统计、回放和业务指纹。新 API 须设置 `THREE_D_REQUIRE_PACKS=1` 和 `THREE_D_REQUIRE_COLD=1`。进程重启后才重新检测数据库布局。
4. 队列仍为空且未放行写入时可执行 `reverse` 恢复原表和原外键。验收通过后 `accept`，再释放锁、恢复采集并确认所有机台新鲜。此后不得直接换回旧表或旧 API。保留实时增量并向前修复，恢复时须重放备份后的变更。回收前核对原表 OID、热冷计数、备份恢复和线上验收，只能移除核准的退役对象，禁止级联。
5. 后续按表备份除全部 `public.three_d_printing_*` 关系以外，须额外保存并先恢复 `public.reject_three_d_printing_audit_mutation()` 和 `public.three_d_printing_reserved_event()`。必须包括 `three_d_printing_event_blocks`、其序列、`three_d_printing_event_keys` 和热表的 `rr3d_reserved_event` 触发器。新实例应先核对两种存储版本、主外键、索引与实际解压，再接入写入。

#### 每日滚动冷压缩

仅适用于已完成首次建档并验收的华康 A 26 或 28 台站点。[定时器](rr-three-d-cold.timer)每天北京时间 02:15 触发一次，[服务](rr-three-d-cold.service)在 03:50 前停止领取新批次，处理预算 90 分钟。错过窗口不补跑。独立进程使用现有表、序列和防重触发器，不重建索引，不重写整表。正常清理后腾出的页供后续写入复用，磁盘文件不一定立即缩小。

- [主机检查](event_rolling_host.py)使用发布互斥锁，校验程序清单、服务版本与存活状态、维护标记、网关、网络清单与上报的机号和证书映射、全站实时上报、磁盘余量和系统压力。与发布冲突、本机余量低于 35 GiB 或条件持续不满足时让出本轮。连接凭据经标准输入传入只读容器，日志只记录进度、校验值和故障类型。
- [分批处理](event_rolling.py)从首次验收的边界小时开始，最远到观测和接收均满七天、且全站留存任务均已处理的完整 UTC 小时。留存游标在第一批数据满 72 小时并被处理后才创建。对缺少游标的机台，只有在同一快照中确认登记和最早接收均在最近 72 小时内、时间按 UTC 有序且没有未来时间，才允许其他机台继续。缺少依据时停止本轮，禁止手填进度。
- 每组至少 8 条，每批最多 256 条。先排除库存、命令、设备状态和审计引用。每批在同一事务写入压缩块和标识映射，读回解压，并在提交前短暂以 NOWAIT 锁核对最新引用和移出的全部 18 列。锁冲突退让并限次重试，校验失败回滚本批。已提交的批次可独立读取。
- `/var/lib/rr-three-d-cold/through.json` 只在整小时处理完后推进，下次重看边界前一小时。查询整段历史需用同时读取冷热数据的工具。多次查询组成的回放须共用同一个可重复读快照，使用本批随附的 `replay_three_d_runs.py`。不要单独备份热表或按热表条数推断历史丢失。
- 更新前核对全量 3D 备份，在断网恢复副本上验证同一版本的故障回滚、断点续跑、重跑、完整回放和业务对账。将上述程序、`event_migration.py`、回放脚本、两个单元文件与 `SHA256SUMS`、`verified.json` 放在 root 私有目录 `/opt/royal-regent/three-d/rolling`。验证凭据须绑定文件清单摘要和真实恢复结果。先执行主机检查 `--check`，首次部署只用 `--pilot` 处理一块，对账后才启用定时器。更新镜像或依赖后须重新验证。
- 运维查看 `systemctl list-timers rr-three-d-cold.timer` 和 `journalctl -u rr-three-d-cold.service`，区分正常完成、无待处理数据、退让（退出码 75）和错误。需要暂停时创建 `/var/lib/rr-three-d-cold/PAUSE`，等待在途事务结束，再停用定时器。核查后移除暂停标记并恢复定时器。保留已验证的压缩块、进度与新写入数据，禁止直接用旧备份覆盖线上库。

#### 资源紧张时分批建索引

在 `index` 阶段、游标为 0、确认尚无影子热表及标识表索引时，可改用 [event_index_batches.run](event_index_batches.py)。仍使用独立的 psycopg 自动提交连接和同一负载保护。原始影子堆放在 `rr3d_heap`，只在空的目标副本创建热表和标识表索引。每批插入后做全部列的双向差集，再提交计数和页码。设备状态主表持续接收生产写入。

热表填满后，如果随机标识插入压力过大，可在 `filling` 的游标 0 从当前已提交页码转用 [event_key_ranges.run](event_key_ranges.py)。每 4,096 页按 64 个互不重叠的 UUID 范围顺序写入。停在 `keys_4096_64` 时必须继续使用该工具，不能跳过未完成的范围。标识全部核对后回到 `event_index_batches.run` 完成三个块索引，再从 `index` 游标 10 继续原 `build` 流程。生产验收后分别核对、移除本次临时堆和迁移进度表，保留正式表、序列、保护触发器及其函数。

已有大量历史数据的 PostgreSQL 实例可通过 `python -m scripts.compact_three_d_legacy_payloads --state /rr-state/backfill.json` 预览首次清理。显式添加 `--execute` 后按堆页分批处理，使用同一个断点文件可从上次提交处恢复。断点目录应挂载在能反映数据库和 WAL 可用空间的文件系统。API 后台继续处理滚动到期数据。需要恢复高频结构化历史时，可在兼容此数据库版本的 API 上设置 `THREE_D_TELEMETRY_SPARSE_HISTORY=false`。

## 同批次备份与恢复

先停止所有业务写入端、连接器和图片/附件上传，记录操作者及冻结时间。SQLite 工具还持有写锁、使用在线备份 API，并对资产复制前后分别计算哈希。遇到文件变化或损坏，不生成可用 manifest。

```powershell
backend/.venv/Scripts/python.exe deploy/three-d-printing/recovery.py backup `
  --database D:/private/frozen/app.sqlite --assets D:/private/frozen/assets `
  --output D:/private/backups/batch-001 --writers-stopped
backend/.venv/Scripts/python.exe deploy/three-d-printing/recovery.py verify `
  --bundle D:/private/backups/batch-001
backend/.venv/Scripts/python.exe deploy/three-d-printing/recovery.py restore `
  --bundle D:/private/backups/batch-001 --output D:/private/rehearsal/restore-001
```

PostgreSQL 在同一个停写窗口使用 `pg_dump -Fc --no-owner --no-acl`；连接信息从受限 `PGSERVICEFILE`/`PGPASSFILE` 读取，不能把密码写在命令行或 Git。然后将归档和资产封装为同批次：

```sh
pg_dump --format=custom --no-owner --no-acl --file=/private/frozen/database.dump
python3 deploy/three-d-printing/recovery.py backup \
  --database /private/frozen/database.dump --assets /private/frozen/assets \
  --postgres --revision 20260904_0099 --pg-restore /usr/bin/pg_restore \
  --writers-stopped --output /private/backups/batch-001
python3 deploy/three-d-printing/recovery.py restore \
  --bundle /private/backups/batch-001 --output /private/rehearsal/restore-001
```

`restore` 对 PostgreSQL 只恢复并校验归档文件；还须在**新建隔离数据库**执行 `pg_restore --exit-on-error --no-owner --no-acl`，检查 Alembic 版本、表数量、业务汇总及资产后，才算数据库恢复成功。自动测试已实际完成这一步。不能把“归档哈希通过”当作数据库恢复通过。

数据库备份不包含现场 VPN 私钥和设备访问码。另用公司受控的加密凭据备份保存 VPN 配置、tailnet 路由/ACL、Connector token、Secret 引用映射、证书指纹及恢复授权记录；清单只登记引用和保管人。禁止将旧敏感 ZIP 或旧 PAT 放到服务器。

## Connector 容器与网络模式

现有 `docker-compose.prod.yml` 的 API 已挂载 `three-d-assets` 持久卷；版本附件也在同一资产根下的 `operations/`。备份应覆盖整个资产根。

`compose.connector.yml` 是独立 Compose 项目，使用 host 网络访问已建立的 VPN。设置私网 HTTPS API 地址、仓库外 token 文件和设备 Secret 目录；Secret 挂载只读，非 root 用户运行，移除全部 capabilities，日志轮转。默认 profile 不启动。

后续现场窗口的命令模板（本次未执行）：

```sh
docker compose -p rr-three-d -f deploy/three-d-printing/compose.connector.yml \
  --profile three-d-connector up -d --build --scale printer-connector=2
```

如使用 VPN sidecar，同一命令追加 `-f deploy/three-d-printing/compose.vpn-sidecar.yml`。镜像必须由运维审核并固定 digest；sidecar 配置按选用 VPN 镜像的入口要求提供，不能把示例当成现场已配置。不要将这两个文件直接并入另一目录的主 Compose 文件，避免相对路径按首个配置文件目录解析。

本机无 Docker CLI/daemon，未宣称镜像构建或容器上线通过。Node 真实进程、MQTT/TLS 模拟、API、PostgreSQL 并发及备份恢复已单独验证。

## Windows 现场网关

无需现场安装 Linux。先由维护人员安装官方 Tailscale 并登录公司管理的网络，再检查固定地址和设备身份。使用 `windows-tailscale-plan.ps1 -PrinterIPs <11个确认地址> -OutputPath <新文件>` 生成审核 JSON，不改变电脑设置。

计划仅发布11个 `/32` 打印机地址，不暴露整个办公网段。审核现有路由后，按 [Tailscale Windows 官方配置步骤](https://tailscale.com/docs/features/subnet-routers/how-to/setup?tab=windows) 发布路由，并在控制台批准路由。保留 Windows 防火墙；tailnet 访问规则只放行 Connector 身份到明确设备的 TCP 8883。无人值守运行、重启恢复、未授权身份拒绝和公网端口关闭都必须实际验证。不得对 Windows 套用 Linux 的 nftables/XFRM/SNAT 命令。

## 单机灰度及回退

1. 完成源快照、最终增量导入和对账；先在隔离副本升级至0099并验证。再次备份实际库和资产后才升级维护窗口内的目标库。
2. 核对11台固定地址、证书指纹、Secret 引用、VPN访问和新鲜网络健康报告。先选择一台没有开放任务或未完成命令的设备。
3. 现场关闭该设备旧写入端，核对物理 MQTT 会话确实断开，留存证据。租约不等同于物理隔离；不能仅凭“旧进程暂停”转移控制权。
4. 生成计划：`cutover.py --database-url-file <私有URL文件> --printer-id <ID> --owner cloud-connector --plan <新JSON>`。检查厂区、站点、连接版本、业务记录水位和备份批次。
5. 使用相同参数及 `--execute --writers-stopped --backup <批次目录> --actor <操作者> --reason <原因>` 应用单机归属。计划过期、记录水位变化、开放任务、未完成命令或健康证据不足都会阻断。脚本不启动服务、不发打印命令、不修改库存。
6. 再按现场授权逐项开启后端 Connector/控制开关和已验证机号，验证状态、暂停/恢复证据、双副本故障接管。通过后逐台重复；不得一次性跳过11台验证。
7. 需回退时停止云端该设备会话，确认没有未决命令/任务；保留并备份新产生的业务数据。生成 `--owner edge-legacy` 的新计划，重新审核并应用，再启动旧写入端。回退只改变所有者并使状态失效，不恢复旧数据库覆盖新增业务。
8. 若需恢复数据库，恢复到全新目录/数据库并先做数据差异与新增记录对账；完成业务确认后另行切换应用连接。禁止直接覆写活跃库，禁止删除迁移报告、源快照和切换审计。

完成现场验收后，记录设备/固件版本、操作者、时间、网络与主备故障证据、手机热点浏览器延迟、回退结果和旧 PAT 撤销凭证，再由负责人确认上线。
