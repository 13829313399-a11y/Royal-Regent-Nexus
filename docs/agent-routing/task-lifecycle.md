# 任务证据与交接

风险分级见[根开发约定](../../AGENTS.md#任务与验证)。各级任务均可直接在交付说明中引用当前版本的测试结果和评审记录，无需另建任务工作区。

## R2 验证与复核

两项检查针对同一候选版本。已提交的改动用提交号标识，未提交的改动按基线和本次完整差异核对，包含相关的暂存、未暂存和新增文件。

- **定向风险验证**　用可复现的用例验证受影响的业务结果和相关风险，记录命令、结果及未覆盖项。
- **独立技术复核**　由未参与实施者对照业务合同、实际变更和验证结果给出结论。

两项均通过才算完成 R2 验收。缺少独立复核时标明「待独立技术复核」。候选变化后，对受影响部分重新验证和复核。

## 跨 Agent 交接

用一份记录说明目标与授权、基础 commit 和 worktree 身份、当前候选与实际修改、受影响合同、真实验证及证据、未完成事项与风险、下一位执行者的具体任务、仍待用户批准的操作。引用仓库相对路径、候选或归档 ID。仓外证据补充存放位置与读取条件。角色以实际参与情况为准。

## 按需使用 close-task

跨 Agent 交接、复杂证据留存或审计归档时，可选用以下工具。命令在仓库根运行。选用工具的 R2 任务使用 `high-risk`，兼有重大 UI 时使用 `high-risk-ui`。

### 记录候选和检查

1. `npm run task:list` 只读显示当前工作区的任务、原状态、分支、HEAD、候选状态和原候选未通过的检查。无有效清单的目录单列。`CURRENT` 仅表示工作区与封存候选匹配；最终证据完整性和关闭资格以 `npm run task:close -- <id>` 的只读预览为准。过期候选的历史 PASS 保留原含义。
2. `npm run task:open -- <id> <profile> <owner> [--cross-review] [--alongside <其他任务文件...>]` 记录已有改动，在被忽略的 `.task-work/<id>/` 保留材料。工具分别核对已有暂存版本与工作副本，原样保留暂存区。
3. `npm run task:knowledge -- <id> UNCHANGED "原因"`，或 `UPDATED "原因" <已改现行文档路径...>`。随后 `npm run task:seal -- <id> [--cross-review] <本任务全部实际变化路径...>`。封存计入未跟踪文件、删除及已有改动的变化。docs 可封存空范围的已授权审计。
4. `npm run task:record -- <id> <check> <PASS|FAIL|BLOCKED> <actor> <reports/或evidence/下的文件...>`。各项检查可独立记录。重复相同知识决定或封存相同指纹会保留检查结果，关闭时仍核验证据。候选、知识决定或必要检查变化后重新取证。

| profile | 默认必要证据 |
| --- | --- |
| docs / code | implementation、validation |
| ui（重大视觉） | implementation、validation、browser、design-review |
| high-risk | implementation、validation、risk-validation、review |
| high-risk-ui | high-risk 各项，另加 browser、design-review |

`--cross-review` 增加独立技术复核（若尚无）和另一位评审者的交叉审核。评审者与实施者分离，交叉审核还与前面的评审者分离。独立评审使用各自的证据文件。工具校验标签、候选与哈希，身份、内容和结论须据实说明。旧 v1 清单沿用原必选检查。

### 同一工作区并行

已有暂存文件保持原样时可以直接开工。任务内变动在封存和验证期间留在工作副本。遇到合并冲突或暂存版本变化，先核对改动归属，保留各方现场。

两个互不依赖的任务共用工作区时，docs、code、ui 可在开工时用 `--alongside` 逐个声明**另一项工作**会改的文件。例如改报价页时，另一人独立维护使用文档，可用 `npm run task:open -- quote-layout ui designer --alongside README.md`。使用仓库相对路径和正斜杠，按文件精确匹配。任务自身的改动和共享依赖留在验证范围。分不清依赖关系时沿用默认全工作区核对。

并行清单 v3 把约定的路径绑定到候选，封存和关闭记录当时的并行差异。并行文件变化可沿用同一候选证据，关闭预览后再变化则刷新预览。未声明的变化仍参与指纹。两个 high-risk 档始终核对整个工作区。

### 基线变化与归档

- `npm run task:rebind -- <id> "原因"` 仅在相同真实工作区、相同具名分支且新 HEAD 继承旧 HEAD 时尝试。旧候选必须可按原指纹重现，两次 HEAD 的净差异须与原范围和原有脏文件互不重叠。重绑保存原清单、材料、两个 HEAD、两个候选、变动路径与原因，全部检查重置。关系不明时可交接或按未完成归档。
- `npm run task:close -- <id>` 只读预览。所有必选检查和证据有效、现行文件无临时引用时，使用 `npm run task:close -- <id> --apply --expect <planDigest>` 归档为 CLOSED。
- `npm run task:abandon -- <id> "原因"` 预览未完成归档；确认摘要后追加 `--apply --expect <planDigest>`。INCOMPLETE 回执保留原候选、原检查、未验/失败原因、证据差异与归档时版本，允许未封存、过期或同工作区旧分支的合法任务退场。
- 归档只移动该任务目录，防碰撞、拒绝链接与越界、复核库存及摘要。期间停止写入证据。跨卷原子移动或锁定失败保留原件。归档及质量结论都不授予 Git 或发布权限。
- `npm run task:restore -- <id> --apply` 从当前工作区命名空间验证库存和文件哈希，恢复独立副本至 `.task-work/.recovered/<id>/`，保留仓外原件。旧 CLOSED 回执继续可恢复。

工具安全与清单兼容测试使用临时仓库运行 `npm run test:task-lifecycle`。
