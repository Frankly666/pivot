# 隔离验收

普通发布运行一次 [release 命令](../release/GITHUB-NATIVE.md)，无需隔离机。本页用于验证涉及部署、更新或数据安全的改动。验收与发布分离，验收不会合并 main、创建 Release 或修改生产。

## 何时才触发三阶段隔离验收

- **安装线**：bootstrap、安装或首启、服务身份或权限、systemd/polkit、运行时或 wheelhouse、支持的 OS/glibc/架构、首装入口或更新槽注册语义变化 → 对受影响主机类型执行 `fresh_install`；新增机型只验证新增支持，不把矩阵摊给以后每版。
- **更新线**：生产更新发现/下载源、主人身份及同源确认、更新 RPC 或确认交互语义、进程排空、写围栏、切槽、就绪判断、故障恢复、私有数据路径/格式变化 → 对受影响路径执行 `same_origin_update`；改坏包检查或拒绝路径时执行 `bad_candidate_isolation`。只改按钮颜色、文案、布局不触发；改变谁能按、按下去批准什么则触发。
- **信任线**：受保护工作流权限/来源、证明绑定、前序或摘要规则、制品投影/格式、生产验证器或晋级行为变化 → 独立审查并用真实受保护批次核验正反例；涉及生产安装/更新消费边界时，再选择对应首装、同址或坏包实测。
- **基础、schema 或 Worker 协议变化**：走显式冷装/新基线声明，在目标环境验证首装；旧基础只验拒绝跨基础更新；若需迁移数据，另做隔离数据副本迁移与恢复验收。新基线首个同基础继任版本可按需补一次定向验证，此后不逐版重复。
- **持久化迁移或数据格式变化**：改变迁移、删除、回填或启动迁移的业务变化不走普通发布，使用隔离数据副本验证迁移与恢复。
- **无法分类**：列出具体未决项请审查，不自动降级，也不默认补齐全套。

## 维护者命令

需要完整隔离验收时，在干净且与 origin/main 一致的检出中使用下列命令。`preflight` 可独立检查，`tag` 会自动重复核对。需要隔离验收时从打标签开始指定同一台 `--test-host`，普通发布的记录不代表隔离验收通过。发布机使用 gh 登录态，隔离主机需要认证时使用自己的[只读凭据](../install/AGENT-INSTALL.md)，不接收发布机令牌。

```sh
python3 scripts/pivot_release_flow.py preflight \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
  --test-host "ssh -o BatchMode=yes isolated@test-host" --remote-sudo
```

预检会核对原仓身份、受保护工作流是否活跃且与模板逐字节一致、三个锁摘要变量、仅仓主可创建且不可更新/删除的 `v*` 标签规则、该提交自己的 Main release line 检查、最新正式版的原生证明与前序锁、`vX.Y.Z` 标签和 Release 未被占用、当前没有活动构建，并只读探测隔离主机。在高风险隔离验收路径中，隔离主机预检通过是打标签的必要条件；任一项失败都在占号、打标签前停止。

`tag` 默认只打印将执行的命令；只有维护者确认同一次预检通过后才显式执行。下例只创建并推送受保护附注标签，不改分支：

```sh
python3 scripts/pivot_release_flow.py tag \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
  --test-host "ssh -o BatchMode=yes isolated@test-host" --remote-sudo \
  --execute --confirm-tag v0.1.9
```

等该标签对应的 Actions 运行成功（只接受第一次运行，`run_attempt` 必须为 1），再把运行编号交给验收入口：

```sh
python3 scripts/pivot_release_flow.py accept \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
  --run-id "$RUN_ID" \
  --test-host "ssh -o BatchMode=yes isolated@test-host" --remote-sudo \
  --reset-command "$ADMIN_RESET_TO_CLEAN_SNAPSHOT"
```

本轮只能从同一个 `run_id` 下载一次批次：三个 Actions artifacts 分别携带 payload、索引和证明；普通候选与 `update-baseline` 候选恰好四件文件，仅 `foundation-only` 冷装候选恰好三件，然后用仓库原有 `verify-build` 核验 GitHub 原生构建证明，再复核远端附注标签、提交和树。任何校验失败都停在验收前，不启动测试机。

只有“候选已完整登记，且已验制品仍一致”的明确续跑才接受 `--resume`。任何断链、非零退出、确认不明或清理失败都立即冻结为结果不明、不可发布，不自动 reset、清理、重试或换机；人工确认旧现场后再使用新批准和新状态文件。半下载、待转正、待登记、证据缺失或错机都不自动恢复，也不承诺丢失回执后仍能救回现场。续跑不重新构建、不重新下载批次，调度端只向 GitHub 复核当前运行元数据：

```sh
python3 scripts/pivot_release_flow.py accept \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
  --run-id "$RUN_ID" --resume \
  --test-host "ssh -o BatchMode=yes isolated@test-host" --remote-sudo \
  --reset-command "$ADMIN_RESET_TO_CLEAN_SNAPSHOT"
```

`--resume` 开始前先把既有判定降为待核验、不可发布，再核对批准主机仍为原绑定实例，并以只读方式复核当前唯一 run、附注标签和不可变 Latest。只有候选完整登记、制品与批准记录一致且任务证据完整时才跳过已完成项：必测项必须有非空尝试、顶层与末次均为 passed，并带该项真实隔离主机回执。半下载、待转正、待登记、缺失或损坏证据、错机及字段损坏都停止；普通候选三项均须真实回执，`foundation-only` 只测首装且始终不可发布，`update-baseline` 只测首装且两个 Web 项固定为 `not_applicable`。查看证据：

```sh
python3 scripts/pivot_release_flow.py status --state /secure/release-flow/state.json
```

## 三项隔离验收

每个项目都在重置后的独立隔离主机上运行，`--reset-command` 必须先恢复到干净的 systemd 快照：

1. `fresh_install`：用候选提交同版本的安装器 `--github-candidate` 从对应类型的已验制品完成空机首装，等待 systemd 服务启动，验证编译后的页面绑定候选提交，并验证无认证请求被拒。
2. `same_origin_update`：先用当前正式版 `--github-stable` 首装并建立同版本受控更新槽，写入一个主人私有标记；再把更新控制器临时换成只读取已验候选目录的进程，通过真实浏览器更新确认接口完成换版。原网址必须切换到候选构建，标记数据必须仍在。
3. `bad_candidate_isolation`：同上建立正式版基线和标记，先让候选被发现并取得一次性确认，再在确认前故意改坏候选更新包，然后提交确认。控制器必须在写入前拒绝坏候选；原构建、原网址和标记数据都继续可用。

候选来源在 `packaging/acceptance/candidate_source.py`，只由验收控制器注入，不在产品安装包和正式更新路径中。生产 `managed.release_source` 仍只构造 `NativeSource`，只认真实原仓 `/releases/latest` 的不可变正式 Release。安装器的 `--github-candidate` 也只在 root 执行、存在可信隔离标记且显式传入独立批准的 `--candidate-run-id` 时可用，并且不登记正式更新槽。

### 显式仅冷装候选

`github-foundation-only-v1` 仅运行真实 `fresh_install`，同时检查没有登记正式更新槽。两个 Web 项显示 `not_applicable`，尝试次数为零，不是通过。从候选记录创建起及失败、续跑全过程均不可发布。冷装通过时，`candidate_acceptance` 可为 `passed`，但 `release_ready` 和 `formal_release` 仍是 `false`。没有可信隔离 marker，或无法核对当前不可变 Latest 的前序索引与证明，即停止。不要以旧安装器尝试三件 Latest，也不要在原实例试升级或回退。变更基础的人工迁移与回退方案不在此流程中。

### 一次性可更新基线候选

`packaging/release/update-baseline` 声明生成标准四件 `github-immutable-v1` 候选，用于一次跨基础构建新的可更新基线，不新增 source 类型。它只运行真实 `fresh_install`，`same_origin_update` 与 `bad_candidate_isolation` 固定为 `not_applicable`、尝试次数为零。两项 Web 更新没有执行，也不是通过，不能据此声称 updater 已验；本流程不要求从旧基础做跨基础 `same_origin_update`。

旧实例的 updater 仍按 foundation 摘要拒绝跨基础网页更新。该四件候选正式发布后，由正式首装建立绑定新基础的更新槽；后续必须移除 `update-baseline` 声明，由 `release` 自动将已发基线的摘要写入下一版附注标签，继续同基础网页更新。空机首装通过时，`candidate_acceptance` 可为 `passed`，`release_ready` 可为 `true`（仍须人工批准，`formal_release` 保持 `false`），两个 Web 项保持 `not_applicable`。失败、续跑或再次变更基础都必须重新人工批准和构建，不自动恢复。

现有三件 `v0.1.20` 不在可升级路径内；不要把它当作四件正式版或已建立更新槽。变更基础的人工迁移与回退方案不在此流程中。

## 隔离主机契约

- 仅限一次性、可丢弃的 Linux x86_64，PID 1 是真实 systemd，系统 `/usr/bin/python3` 为 3.11+；不得指向 83 生产、8441、共享 Nginx、任何现有数据库或用户数据。
- root 独占保护 `/etc/pivot2-acceptance/isolated`，内容必须精确为 `pivot2-isolated-acceptance-v1\n`，且目录和文件不能被其他账号改写。
- 预检绑定由 root 保护的非零 machine-id 与 OpenSSH Ed25519 主机公钥的组合摘要。快照必须保持这两个值；克隆须生成各自唯一的值；SSH 主机密钥须已受信。旧预检没有此绑定不能续跑。每次 reset 前先只读复核原批准主机身份与 marker（可有上项遗留 Pivot）；reset 后在同一个 SSH 连接内重新核对身份、marker、空机和目标不存在，明确 READY 后才发送归档字节。远端在 root 私有暂存目录收完整包，核对长度、摘要、归档安全和解包成功，再原子转正并执行。拒绝或结果不明时立即停止，不在该主机执行后续命令。
- 每个进入实测项的回执记录目标 Linux 内核、架构、glibc、PID 1 和 systemd 版本。只覆盖实测主机，不能证明更低 glibc 版本也能运行。
- `--reset-command` 由维护者提供并经管理员审核，每项测试和每次续跑前都恢复到干净快照；测试不得依赖上一次留下的状态。
- 验收浏览器入口是仅监听回环地址、由专用 `pivot2-ingress` UID 转发到产品 UNIX 套接字的临时 Basic Auth 连接器，只用于本流程验证真实更新确认 RPC、SO_PEERCRED 和页面切换。它不是公司生产入口的同级替代，不修改共享 Nginx、DNS、证书或生产认证。

## 模拟演练与真实记录

本轮已运行的演练只验证调度、失败停点与续跑语义：

```sh
python3 scripts/pivot_release_flow.py rehearse --output packaging/acceptance/rehearsal
```

本轮固定结果见 [rehearsal/summary.json](rehearsal/summary.json)。

`rehearse` 不访问 GitHub、不创建标签、不触发 Actions、不创建 Release、不连接任何主机。输出固定标记 `kind: simulation-only`、`formal_build: false`、`real_host_tests: false`，不能当成正式构建或真实发版。真实运行的 `accept` 状态标记 `evidence_kind: real`，并同时保留完整提交、运行编号、运行尝试、全部制品摘要、证明核验结果和每个项目每次尝试的记录；两种记录不得混写。
