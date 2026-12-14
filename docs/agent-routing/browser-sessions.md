# 多会话浏览器配置与连接诊断

### 临时多角色联调

优先在已有 Chrome DevTools MCP 服务用 `new_page` 分配不同的 `isolatedContext`，例如本轮申请人与审核人各取一个新名称。分别在页面正常登录，按返回的 `pageId` 操作，核对岗位、厂区和授权结果。同名上下文共享 Cookie 和存储，适合测试同账号跨标签同步。结束后关闭本次创建的测试页。

需要复现同一浏览器切换身份、退出重登或切厂残留时，保留原会话。只有需要跨次保留登录或独立浏览器进程时才考虑下方配置。全局配置、权限及账号操作遵守[授权边界](../../AGENTS.md)。

### 跨次复用登录

需要同时点验、又想下次沿用登录时，给每个同时操作的测试会话分配一个具名的 Chrome DevTools MCP 服务和一个固定的 Chrome 资料目录。比如纸箱仓管用 `chrome-devtools-carton`，布料仓管用 `chrome-devtools-fabric`。同一时间还要用东康账号操作，就另分一个供应商目录。下次同一岗位继续选原来的服务，登录有效期内可以接着用。日常使用的 Chrome 可以照常开着。

### 独立服务的配置示例

使用官方插件时，日常调试和临时多角色联调共用插件提供的服务。可用 `codex mcp list` 核对入口，插件管理的服务可以没有对应的 TOML 段。下例适用于已获授权、需要多个持久资料目录且自行管理启动项的环境。

1. 在运行 Codex 的电脑打开用户级 `~/.codex/config.toml`（Windows 通常在 `%USERPROFILE%\.codex\config.toml`）。找到现有的本地启动项，如 `[mcp_servers.chrome-devtools]`。下文服务名仅为示例，配置和调用时以本机实际名称为准，无须重命名已有服务。复制这段配置，分别命名为 `[mcp_servers.chrome-devtools-carton]` 和 `[mcp_servers.chrome-devtools-fabric]`。已有同名条目就编辑该条目。保留原入口，同时沿用原来的程序、启动参数、超时和工具权限。原服务若有单独的环境或权限子表，副本的子表也使用对应的新服务名。机器上的安装路径和浏览器资料留在本机。
2. 在每个副本的 `args` 数组末尾加上**一个不同的** `--userDataDir=绝对路径` 字符串。下面这段 PowerShell 只打印两个可直接放进 TOML 数组的字符串，按顺序分别给纸箱和布料使用。连同双引号复制，用逗号与原数组元素隔开。

   ```powershell
   'carton-warehouse', 'fabric-warehouse' | ForEach-Object {
       $profilePath = Join-Path $env:USERPROFILE "RR-QA\Chrome\$_"
       ConvertTo-Json -InputObject "--userDataDir=$profilePath" -Compress
   }
   ```

   这种做法适用于由 MCP 启动 Chrome 的本地服务。如果副本已经配置 `--userDataDir`，替换旧值即可。固定目录模式与 `--isolated` 临时模式二选一。原配置若通过 `--browserUrl`、`--wsEndpoint` 或 `--autoConnect` 接入已运行的浏览器，资料目录由启动那个 Chrome 的进程决定。团队包里的 `--workspace` 只指定工具可访问的文件目录。
3. 在 Codex 中重新连接 MCP，或开启能加载这份配置的新会话。确认工具列表中出现相应服务名。纸箱会话可以直接说「用 `chrome-devtools-carton` 点验纸箱仓管」，布料会话选 `chrome-devtools-fabric`。两边同时保持连接，各用自己的 `list_pages` 取页面，再对返回的页面调用同一服务的 `take_snapshot`。两边都能读到快照，才说明两条连接可同时使用。随后在各自页面打开测试网址，核对岗位账号和厂区。空白页的快照只证明调试连接可用。

偶尔并行、用完即可丢弃登录的任务，可以给本地 MCP 启动参数加 `--isolated`，每个独立启动的实例会获得自己的临时目录。关闭后临时目录会清理。上面这些选项在 MCP **启动时**生效，给 `list_pages` 加参数或反复点击同一个旧入口都不会换目录。

### 连接失败时怎么看

| 实际看到的提示 | 当前会话怎么处理 |
| --- | --- |
| `already running`，报错路径仍以 `chrome-devtools-mcp/chrome-profile` 结尾 | 当前调用仍用了默认目录。核对实际选用的服务名、它的 `args` 和报错路径，再重新连接已配置的入口。Windows 的路径分隔符显示为反斜杠。 |
| `already running`，路径已经是自己的测试目录 | 确认哪个会话正在用这个入口。可以等该执行者释放它，也可以给并行任务另分一个目录和入口。保留别人的窗口和锁文件。 |
| 换了目录后出现 `Target closed` | 浏览器在读取标签页前断开了。检查这个服务实际启动的 Chrome、退出信息和本机启动日志，并在运行该服务的环境复测。可以在该服务的参数中临时指定 `--logFile=<本机可写的诊断日志路径>`。交接时记下服务名、报错及尚未点验的页面。 |
| 能读到快照，但打开项目后停在登录页或看不到目标菜单 | 调试连接已通。接下来查测试网址、账号登录、岗位权限和厂区，沿用项目原有授权。 |
| `close_page` 长时间等待，其他工具也在排队 | 核对本次测试窗口、未保存提示和 DevTools 面板。仅处理自建页，确认没有用户草稿后从浏览器关闭测试标签，用 `list_pages` 复核剩余页面。 |

配置参考见 [Chrome DevTools MCP 启动选项](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/configuration.md) 和 [Codex MCP 用户配置](https://developers.openai.com/codex/mcp)。
