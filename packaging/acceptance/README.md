# 维护者：一次预检、一次构建、可续跑的隔离验收

本流程复用现有受保护标签工作流 `.github/workflows/tag-candidate.yml`、固定依赖摘要、`scripts/pivot_github_native_release.py verify-build` 和 GitHub 原生证明。它只负责候选构建后的隔离验收，**不会合并 `main`、不会创建 Release、不会修改生产实例**。正式发布仍须人工明确批准，并严格按 [GitHub 原生发行流程](../release/GITHUB-NATIVE.md) 建草稿、上传同一次运行的四件制品、核验后发布不可变正式版。

## 维护者命令

先在干净的独立 `main` checkout 上运行只读预检。`--commit` 必须是当前 `origin/main`，工作区必须干净：

```sh
python3 scripts/pivot_release_flow.py preflight \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
  --test-host "ssh -o BatchMode=yes isolated@test-host" --remote-sudo
```

预检会核对原仓身份、受保护工作流是否活跃且与模板逐字节一致、三个锁摘要变量、仅仓主可创建且不可更新/删除的 `v*` 标签规则、该提交自己的 Main release line 检查、最新正式版的原生证明与前序锁、`vX.Y.Z` 标签和 Release 未被占用、当前没有活动构建，并只读探测隔离主机。隔离主机预检通过是打标签的必要条件；任一项失败都在占号、打标签前停止。

`tag` 默认只打印将执行的命令；只有维护者确认同一次预检通过后才显式执行。该命令是唯一会触发构建的入口，只创建并推送受保护附注标签，不改分支：

```sh
python3 scripts/pivot_release_flow.py tag \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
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

本轮只能从同一个 `run_id` 下载一次批次：三个 Actions artifacts 解出且仅能解出四件文件，然后用仓库原有 `verify-build` 核验 GitHub 原生构建证明，再复核远端附注标签、提交和树。任何校验失败都停在验收前，不启动测试机。

失败或网络中断后只续跑，不重新构建、不重新下载批次；调度端也不重新向 GitHub 取件：

```sh
python3 scripts/pivot_release_flow.py accept \
  --repo /secure/clean-main-checkout \
  --version 0.1.9 --commit "$MAIN_SHA" \
  --state /secure/release-flow/state.json \
  --run-id "$RUN_ID" --resume \
  --test-host "ssh -o BatchMode=yes isolated@test-host" --remote-sudo \
  --reset-command "$ADMIN_RESET_TO_CLEAN_SNAPSHOT"
```

`--resume` 在调度端只读取已记录的本地批次，核对其四件摘要、单次运行声明和基线条目；跳过已通过项，只重跑失败项和此前尚未执行的项。隔离主机执行候选验收时仍须通过既有验证器读取原仓受保护标签状态；这条链路若受网络影响，也只重试尚未通过的项。查看证据：

```sh
python3 scripts/pivot_release_flow.py status --state /secure/release-flow/state.json
```

## 三项隔离验收

每个项目都在重置后的独立隔离主机上运行，`--reset-command` 必须先恢复到干净的 systemd 快照：

1. `fresh_install`：用候选提交同版本的安装器 `--github-candidate` 从四件已验制品完成空机首装，等待 systemd 服务启动，验证编译后的页面绑定候选提交，并验证无认证请求被拒。
2. `same_origin_update`：先用当前正式版 `--github-stable` 首装并建立同版本受控更新槽，写入一个主人私有标记；再把更新控制器临时换成只读取已验候选目录的进程，通过真实浏览器更新确认接口完成换版。原网址必须切换到候选构建，标记数据必须仍在。
3. `bad_candidate_isolation`：同上建立正式版基线和标记，先让候选被发现并取得一次性确认，再在确认前故意改坏候选更新包，然后提交确认。控制器必须在写入前拒绝坏候选；原构建、原网址和标记数据都继续可用。

候选来源在 `packaging/acceptance/candidate_source.py`，只由验收控制器注入，不在产品安装包和正式更新路径中。生产 `managed.release_source` 仍只构造 `NativeSource`，只认真实原仓 `/releases/latest` 的不可变正式 Release。安装器的 `--github-candidate` 也只在 root 执行且存在可信隔离标记时可用，并且不登记正式更新槽。

## 隔离主机契约

- 仅限一次性、可丢弃的 Linux x86_64，PID 1 是真实 systemd，系统 `/usr/bin/python3` 为 3.11+；不得指向 83 生产、8441、共享 Nginx、任何现有数据库或用户数据。
- root 独占保护 `/etc/pivot2-acceptance/isolated`，内容必须精确为 `pivot2-isolated-acceptance-v1\n`，且目录和文件不能被其他账号改写。
- `--reset-command` 由维护者提供并经管理员审核，每项测试和每次续跑前都恢复到干净快照；测试不得依赖上一次留下的状态。
- 验收浏览器入口是仅监听回环地址、由专用 `pivot2-ingress` UID 转发到产品 UNIX 套接字的临时 Basic Auth 连接器，只用于本流程验证真实更新确认 RPC、SO_PEERCRED 和页面切换。它不是公司生产入口的同级替代，不修改共享 Nginx、DNS、证书或生产认证。

## 模拟演练与真实记录

本轮已运行的演练只验证调度、失败停点与续跑语义：

```sh
python3 scripts/pivot_release_flow.py rehearse --output packaging/acceptance/rehearsal
```

本轮固定结果见 [rehearsal/summary.json](rehearsal/summary.json)。

`rehearse` 不访问 GitHub、不创建标签、不触发 Actions、不创建 Release、不连接任何主机。输出固定标记 `kind: simulation-only`、`formal_build: false`、`real_host_tests: false`，不能当成正式构建或真实发版。真实运行的 `accept` 状态标记 `evidence_kind: real`，并同时保留完整提交、运行编号、运行尝试、四件制品摘要、证明核验结果和每个项目每次尝试的记录；两种记录不得混写。

## 本轮未验证项

- 没有为演练创建标签、正式候选构建或 Release；演练不代表 GitHub Actions 已成功构建新版本。
- 没有在真实隔离 systemd 主机上执行三项实测；Linux 构建、空机首装、原网址换版和坏候选隔离的真实结果仍为未验证。
- 临时回环入口只覆盖页面、私有标记和更新确认/状态接口，没有覆盖生产公司入口、SSE、长连接或大附件。
- 无 systemd 主机、Worker 底座升级和跨版本数据库迁移不在首期范围，未实现也未验证。
