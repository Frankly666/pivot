# 私有编程项目绑定（候选）

此入口默认关闭。仅在明确隔离的 owner-only 本机部署、专用数据库、已有安全 owner cookie 下配置。当前仅交付 API，不提供前端项目选择器。首次不公开端口，不信任外部代理，不启用 hosted preview。AppSettings.coding_projects 由可信启动方注入：key → CodingProject(完整 Git commit, 已授权 Worker ID 元组)。None 表示原有未启用实例，空映射表示只关闭新选择且保留私有 API。含私有项目的数据库不能用默认公开配置重新挂载。

- 从同源 Web 用户 API 读取 /coding-projects，仅列可选短 key。普通 /messages 提交可显式传 project_key，后端从可信配置冻结完整版本。正文里的仓库名、路径、网址或提交皆不授予权限。一次选择只用于新建一张编程卡，不能给原卡换项目；必须由同源 owner 选择，不用于 IM 或 Super Agent CLI。已受理消息以原 key 幂等重放，配置换提交不重写原作业。同卡续办保持原绑定。旧跟进表单和旧编号动作不能新建未绑定项目的编程卡，应从已授权项目新建；旧回执及只读跟进不变。
- Worker TOML 在 project_root 提供唯一受信的本地 checkout 根，并配置 [projects.短键] 的 directory（根内相对目录）和 base_sha（完整同一提交）。需要 Linux、真实 Git 和已审核 Claude Code 执行器。只有项目已授权的签名 Worker 能领对应 key/commit；当前已验证路径或提交不符不执行，不克隆、不回退 HEAD。已存在的同名 worktree 需先私下核对，不自动覆盖或重跑。旧 unbound worktree 不再被派进空目录。
- 报告不代替 Git 证据。本候选证明选中的真实 checkout，不新增自动 Git diff/PR/发布，也不是隔离任意工具或模型代码的沙盒。换到真模型并允许工具前需另验隔离的文件可见性、外联限制和独立的测试执行。验收只用合成仓，不运行或上传真实用户项目。

升级先更新控制面，再启用带项目配置的 Worker；旧控制面的领取请求不支持新增的项目库存字段。回滚前先停专用项目 Worker（或移除其项目配置并用普通 Worker 配置重启），停止接收新编程卡可把 `coding_projects` 设为空映射。不能把存有私有项目卡的数据库挂回缺少私有读面保护的旧控制面。

试用只接受由操作者创建、持有并核验的合成 Git checkout：其目录祖先、仓库及 `.git` 都不可由无关账号或模型修改；不用自定义过滤器，不从外部导入未审 Git 配置。当前不自动核验这些全部准入条件。首版私有编程卡不提供终端接管，不上报宿主机工作区路径，仅有前端兼容的相对路径证据。

## Optional local Git evidence (P0)

Off unless the operator has explicitly selected **exact** non-hidden file paths on both
sides: `CodingProject(..., git_snapshot_paths=("src/stock.py",))` in the private
control-plane settings, and e.g. `[git_snapshot_paths]` with
`fixture-stock = ["src/stock.py"]` in the already-private Worker TOML. The capture
is the intersection, not a checkout or project-tree export. Do not select files
that may contain secrets. This is not a sandbox or permission to upload real
user projects in test runs. The capture does not inspect live Git status, the
index, branches, mode-only changes, rename ancestry, external diff, or a model's
purported patch. After a successful executor process has ended, it reads only
bounded UTF-8 regular files, compares exact bytes against the pinned commit,
and records the observed detached HEAD. Unsupported, unreadable, and oversized
files are omitted, not marked deleted. An open branch ref or a lost lease keeps
the evidence unavailable without altering the ordinary Job report.

The private owner workbench alone may read accepted captures. Start with
`GET /api/v1/user/tasks/{task_id}/git-snapshots`; request a file only through the
returned snapshot event and file IDs. New accepted attempts do not overwrite
older evidence; no active Worker path or global SCM query is accepted. Access is
rechecked against the current project, worker and per-file scopes. The API
refuses expired evidence (7 days); physical retention and backup policy for the
separate `private-git-evidence` store still belong to the operator. The SHA is
an integrity check, not a bearer token. Existing report/delivery completion and
this optional evidence are distinct.
