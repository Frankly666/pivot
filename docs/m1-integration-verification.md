# M1-E 集成验证 · 合并 M1-C / M1-D 并上线（集成者卡）

> 日期：2026-12-04 夜 → 2026-12-05 凌晨 · 主树 `/data/workspace/TencentProject/pivot2` · 分支 `feat/console-visual-restoration`
> 授权：用户派发即授权（本地串行合并、备份、重启、冒烟、清理、文档、提交）。未 push、未碰 `main`、未碰 8421 / nginx / 旧仓 / 生产 Magpie / volcengine。

## 1. 结论

| 项 | 结果 |
| --- | --- |
| merge M1-C（`wip/m1-route`） | `3799eaf` `merge: M1-C one-sentence dispatch (wip/m1-route)` |
| merge M1-D（`wip/m1-worker`） | `9884514` `merge: M1-D worker stability (wip/m1-worker)` |
| 收尾提交 | 见本文件所在提交 `chore(m1): integrate one-sentence dispatch and worker stability` |
| 三项自然口语冒烟 | **全部通过**（见 §4） |
| 8441 / Worker 从主树运行 | 是（pid 见 §5） |
| 两棵 worktree 与分支 | 已删（`m1-route`、`m1-worker`；临时门禁树 `m1e-gate` 亦已删） |
| 他人改动 | 原样未动（`m2-0` worktree 未碰；主树未 stash/checkout/reset） |

## 2. 预检与合并

合并前主树 `git status --short` 为空（干净），HEAD `9c9deb9`（M1-B 收尾）。
两条待合分支与主树的 merge-base 均为 `c99e15f`，各 1 个提交：

- `304d6b8` feat(router): dispatch on one sentence for attachments and reading work
- `03c73b4` feat(worker): contain executor processes, reap crash leftovers, clarify readonly refusal

两次 `git merge --no-ff` 均一次成功，无冲突。

## 3. 门禁（一律在临时干净树 `pivot2-wt/m1e-gate` 跑）

| 阶段 | 日志 | 结果 |
| --- | --- | --- |
| merge M1-C 后 | `.artifacts/m1e/done-route.log` | `DONE 8/8`、`shape violations: 0` |
| merge M1-D 后（首次） | `.artifacts/m1e/done-worker.log`（首跑） | `DONE 7/8`：`FAIL unit` → `tests/test_m1worker_stability.py::test_sigtermed_worker_ends_the_whole_process_group` |
| merge M1-D 后（复跑） | `.artifacts/m1e/done-worker.log` | `DONE 8/8`、`shape violations: 0` |
| 收尾提交后 | `.artifacts/m1e/done-final.log` | 见该日志 |

### 3.1 偶发失败的处理（自决：保留合并，记入遗留）

失败断言是 `facts["record_left"] is False`（「有序停止的 Worker 不留遗留记录」）。
定位：测试用独立子进程跑一个最小 Worker（`install_signal_kill` + 后台线程 `execute_job`），SIGTERM 后主进程可能在
`execute_job` 线程执行到 `self.child_records.remove(job_id)` 之前就退出，于是记录文件残留。这是**测试自身的竞态**，
不是产品缺陷：进程组本身在 3 秒内全部结束（`gone_within_3s` 为真），下一任 Worker 启动时也会把它当 `gone` 清掉。

判定为「非合并引入」的证据：

- 合并后树单独跑该用例：15 次中失败 2 次。
- **合并前**的 `pivot2-wt/m1-worker` 树（`03c73b4`）单独跑同一用例：8 次中失败 1 次。

按「最小改动、可回滚」：未 revert merge、未改 `pivot_worker/` 或 `tests/`（两者都在禁区），保留合并并把该偶发记入
§7 遗留 E1。

## 4. 自然口语冒烟（经用户 API，本机 Magpie 真模型，真 Worker `m1-worker-8441`）

三条消息里都没有出现「派后台 Worker」等字样。附件用 M1-A 同款「供应商报价单.txt」（3 家报价、40 台、预算 50 万）。

| # | 消息 | 预期 | 结果 | task_id | 耗时 |
| --- | --- | --- | --- | --- | --- |
| a | 上传 `供应商报价单.txt` + 「帮我看看这份报价哪家最划算」 | 派 `research` → `done`，有 report 产物 | **通过**。主脑回「我理解为「分析供应商报价并推荐」，已派给 `research`」；任务 `done`、`plugin=research`、`access=readonly`；产物 1 份 `kind=report`（2536 字节）；结论含三家总价与推荐 | `tsk_ece59d819bae43` | 约 53 秒（23:58:08 → 23:59:01） |
| b | 「读一下 /data/workspace/TencentProject/pivot2/.artifacts/m1/scratch/t8-smoke.md，负责人是谁」 | 派单 → `done`，答出周铭 | **通过**。主脑回「我理解为「读取文件确认负责人」，已派给 `research`」；结论「负责人是 **周铭**」，并附原文路径依据；产物 1 份 `kind=report`（214 字节） | `tsk_b5c2407e55f54f` | 约 10 秒（23:59:12 → 23:59:22） |
| c | 「你好，今天星期几」 | 直接回答，不建任务 | **通过**。主脑回「你好，今天是星期三。」；未新建任务（最新任务仍是 b 的 `tsk_b5c2407e55f54f`） | 无 | 约 2 秒 |

真 Job 数：2（≤5）。证据：`.artifacts/m1e/{att-a,post-a,task-a,post-b,task-b,post-c}.json`。
结束后 `ps` 确认**无残留 `claude -p`**（其余 `claude` 进程属其它会话，未动）。

## 5. 上线

- 备份：`pg_dump --format=custom pivot2_dev` → `.artifacts/m1e/pivot2_dev-before.dump`（84 KB，M1-E 重启前）。
- `scripts/local-stack.sh down` → `up` → `status` 全部成功；`/api/health` = `{"ok":true,"contract":"pivot2","plugins":4}`。
- 8441 与 Worker 均从主树启动（见 §6 的 pid）；Worker `wrk_6d83126360e8` 的 `last_seen_at` 持续更新（23:57:02 → 00:00:40）。
- Worker 日志：启动行 `worker m1-worker-8441 (wrk_6d83126360e8) -> http://127.0.0.1:8441 readonly_only=True executors=['claude-code']`。
  **没有「遗留清理行」**：`reap_orphans()` 只在 `state/children/` 里有记录时才逐条打 `orphan job=… -> …`；
  本次启动时该目录不存在（上一任 Worker 有序退出、未留记录），故无输出——属预期，不是漏跑。
- m1d 隔离栈（端口 37121、`m1d/pgdata` 的 postgres、`m1d-worker`）在步骤 3 之前**已停**，无需再停。
- M1-D 证据已搬：`.artifacts/m1d/`（`cp -a` 语义，排除 `pgdata`、`blobs`，共 484K）。

## 6. 清理

| 对象 | 动作 |
| --- | --- |
| worktree `pivot2-wt/m1-route` + 分支 `wip/m1-route` | `scripts/wt.sh rm m1-route` → 已删 |
| worktree `pivot2-wt/m1-worker` + 分支 `wip/m1-worker` | `scripts/wt.sh rm m1-worker` → 已删 |
| 临时门禁树 `pivot2-wt/m1e-gate` + 分支 `wip/m1e-gate` | `scripts/wt.sh rm m1e-gate` → 已删 |
| 残留 postgres `/data/tmp/tmptjqwnj1g/pg`（pid 1961248，ppid=1，12-04 21:05 启动） | `pg_ctl -D … stop -m fast` → `server stopped` |
| 残留 postgres `/data/tmp/tmpogx4xxlg/pg`（pid 1962072，ppid=1，12-04 21:05 启动） | `pg_ctl -D … stop -m fast` → `server stopped` |
| 其余 postgres（只列出，未动） | `integrated/home/.local/share/pivot2/postgres`（pid 26126）、`pgdata_dev`（pid 1741175，8441 在用）、`composer/live-runtime/pg`（pid 3082883） |

说明：`pg_ctl` 拒绝以 root 运行，而 postgres 属主是 `pgserver`（uid 1000），故用
`setpriv --reuid=1000 --regid=1000 --clear-groups … pg_ctl -D <目录> stop -m fast` 执行，语义与指令一致（fast 停库）。

`scripts/wt.sh ls` 现状：只剩 `m2-0`（`wip/m2-0`，clean，属其它卡，未碰）。

## 7. 遗留

- **E1（新增）**：`tests/test_m1worker_stability.py::test_sigtermed_worker_ends_the_whole_process_group` 偶发失败
  （约 10–20%），根因是测试竞态（§3.1），合并前后均复现；建议后续在 Worker 泳道卡里把断言改成「进程组 3 秒内全灭，
  且记录要么已删、要么可被下一任 `reap_orphans` 判为 `gone`」。
- **L1 / L2**：不变（插件收窄、进程物理隔离与 `ANTHROPIC_*` / `CLAUDE_CODE_*` 剥离）。按用户决定，**插件按 Worker 能力过滤
  与「不领取」推迟到 M3-0**（方案已写在 `docs/m1-route-verification.md` §8、`docs/m1-worker-verification.md` §6）。
- **L3**：结论已定——CLI 对未知模型 ID 只在 stderr 打 `[claude-code:unrecognized_model]`，不影响执行；根治在网关侧
  （Magpie 为这些 ID 提供 served catalog / `modelOverrides`）或换 CLI 认识的模型 ID；未知模型的请求体 `max_tokens` 被压到 32000。
- **L4 / L6**：已修（M1-C 路由规则、M1-D 四层防孤儿）。
- **L7**：废弃（`rollback-8441.sh` 未实跑且会丢弃 21:20 之后全部数据；改用 M1-E 的 dump 恢复，见 `docs/m1-loop-runbook.md` §3）。
- **L8（新增）**：主脑仍收附件正文全文，所以它可能自己先算一遍；M1-C 已让「分析 / 比较附件」默认派单，但正文仍进主脑上下文
  （见 `docs/m1-route-verification.md`）。
- H4 进程物理隔离未通过；产物未绑 `fencing_token`；结论判定是词表规则；真 Worker 仅限本机 readonly；未 push、未部署。
