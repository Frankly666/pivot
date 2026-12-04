# M1-A / M1-B Runbook · 在 /pivot2/ 亲手验收

> 适用状态：M1-A 已合并进主树（merge `c99e15f`）。8441 与真 Worker 由 `scripts/local-stack.sh` 从**主树**常驻。

## 0. 现在跑着什么

| 组件 | 位置 | 说明 |
| --- | --- | --- |
| 控制面 8441 | `bash scripts/local-stack.sh status`；日志 `.artifacts/local-stack/8441.log` | 主树代码，库 = 主树 `.artifacts/pgdata_dev` 的 `pivot2_dev`（`0002`） |
| 真 Worker | `bash scripts/local-stack.sh status`；日志 `.artifacts/local-stack/worker.log` | `m1-worker-8441`，只接 `access=readonly` |
| 前端 | 公网 `https://franklynxu-any82.devcloud.woa.com/pivot2/`（nginx → 主树 `frontend/dist`） | 本卡未改前端源码 |
| 隔离栈 58549 | 已停（M1-B 清理，`pgdata_m1` 的 postgres 已结束） | P1–P6 的演练栈；证据已搬到主树 `.artifacts/m1/` |

主脑模型：库内设置（当前 `workbuddy/hy4flash`），经本机 Magpie `127.0.0.1:3425`。
Worker 模型：`workbuddy/kimi-k3.1-pro`，备选 `workbuddy/minimax-m4`。

## 1. 亲手验收 3 个任务

打开 `https://franklynxu-any82.devcloud.woa.com/pivot2/`。顶栏应显示「在线」；若显示「无阻塞」旁的模型名与本节一致即可。

### 任务 A · 从 scratch 读资料（不带附件）

1. 在底部输入框输入（路径固定为 `/data/workspace/TencentProject/pivot2`）：

   ```text
   请派后台 Worker 做只读调研：读取 /data/workspace/TencentProject/pivot2/.artifacts/m1/scratch/t1-scratch.md，汇总蓝鲸项目 11 月下旬到 12 月初的进展，并列出仍然待办的事项。
   ```

2. 预期：主脑回「我理解为「…」，已派给 `research`」；任务墙「后台运行中」出现卡片，摘要随工具调用变化（`调用工具 Read: …`）。
3. 约 15–60 秒后卡片移到「最近已完成」，显示结论与一个产物链接（`.md`）。点开可看完整报告。
4. 点卡片打开详情：状态「已完成」、权限 `readonly`、任务产物可下载。

### 任务 B · 带附件

1. 点输入框的附件按钮，上传 `.artifacts/m1/scratch/t2-attachment.txt`（或任意 `text/plain`、`text/markdown`、PNG、JPEG，≤8 MiB）。
2. 输入：

   ```text
   把这份供应商报价单交给后台 Worker 做只读分析：按总成本与保修条件比较 A、B、C 三家，给出推荐并说明理由。
   ```

3. 预期：同样派给 `research`；Worker 会 `Glob` / `Read` 受控附件目录里的 `input-1.txt`；结论给出三家总价与推荐。

### 任务 C · 故障时间线

1. 输入：

   ```text
   请派后台 Worker 做只读调研：读取 /data/workspace/TencentProject/pivot2/.artifacts/m1/scratch/t3-incident.md，按时间线梳理这次 checkout-api 故障的经过，并指出尚未解决的风险。
   ```

2. 预期：结论含 02:14 → 03:05 的时间线，并指出「连接泄漏根因未定位」。

### 返工（任选一个已完成任务）

1. 点开已完成任务的详情，在底部输入框（详情页自带）输入：

   ```text
   这个任务需要返工：请在原来的基础上，把每条进展后面补上对应的负责人。仍然只读，不要修改文件。
   ```

2. 预期：同一任务 `第 2 轮`、重新进入「后台运行中」、完成后再次「已完成」，产物多一份。

> **措辞要点**：主脑对「分析 / 比较附件」这类请求有时会自己直接回答而不派单（见「已知风险」R1）。
> 想确保走 Worker，请在句首写「请派后台 Worker 做只读调研：」或「把这份…交给后台 Worker」。

### 验收清单

- [ ] 三个任务都经过「后台运行中 → 最近已完成」
- [ ] 每个任务详情里都有产物链接，点开是完整报告
- [ ] 返工后任务显示「第 2 轮」
- [ ] 任务墙全程无横向溢出（390 宽也试一下）

## 2. 启停（8441 + Worker 一起）

```bash
cd /data/workspace/TencentProject/pivot2

# 看状态：两个 PID、/api/health、Worker last_seen_at
bash scripts/local-stack.sh status

# 停（只停 pid 文件记录的进程组）
bash scripts/local-stack.sh down

# 启（8441 + Worker 都从主树起；已起则拒绝重复启动）
bash scripts/local-stack.sh up
```

- pid 文件：`.artifacts/local-stack/{8441,worker}.pid`；日志：`.artifacts/local-stack/{8441,worker}.log`
- 环境文件：`~/.config/pivot2/local-stack.env`（0600）。首次 `up` 会从**当时正在跑的** 8441 进程
  `/proc/<pid>/environ` 抄出 `PIVOT_MODEL_CONSOLE_*` / `PIVOT_MAGPIE_URL` / `PIVOT_MAGPIE_TOKEN`（只抄名字，不打印值），
  之后每次 `up` 从该文件读。若该文件丢失且没有可抄的 8441 进程，`up` 会直接报错。
- admin 令牌：`~/.config/pivot2/admin-token`（0600）。不存在时 `up` 生成 32 字节随机值；`PIVOT_ADMIN_TOKEN` 由脚本从该文件读入。
- 只想跑一次 Worker（有单就执行，没有就返回）：

  ```bash
  PYTHONPATH=$PWD .venv/bin/python -m pivot_worker run --config $PWD/.artifacts/m1/worker-8441/pivot2.toml --once
  ```

Worker 被杀掉不会丢任务：租约 120 秒过期后任务退回 `queued`（`等待重试`），Worker 重启后自动重领。
最多重试 3 次（退避 30s / 120s），之后任务 `failed`。

**重新配对**（库被恢复、或换了控制面时）：

```bash
B=http://127.0.0.1:8441
JC=$(curl -s -X POST $B/api/v1/admin/join-codes -H 'content-type: application/json' \
     -H "X-Admin-Token: $(cat ~/.config/pivot2/admin-token)" -d '{"ttl_s":600,"uses":1}' \
     | python3 -c "import json,sys; print(json.load(sys.stdin)['join_code'])")
PYTHONPATH=$PWD .venv/bin/python -m pivot_worker enroll --server $B --join-code "$JC" \
  --name m1-worker-8441 --state-dir $PWD/.artifacts/m1/worker-8441/state
```

凭据写在 `.artifacts/m1/worker-8441/state/enrollment.json`（0600），不会打印到终端。

## 3. 回滚 8441

一键回滚（`local-stack down` → 用 M1-A 切流前的 dump 恢复 `pivot2_dev` → 在 `/tmp/pivot2-rollback` 检出 `c3f063f`
并按原参数拉起 8441 → 健康检查）：

```bash
bash /data/workspace/TencentProject/pivot2/.artifacts/m1/p8/rollback-8441.sh
```

- 备份：`.artifacts/m1/p8/pivot2_dev-before.dump`（71 KB，2026-12-04 21:20，M1-A 切流前）
- 旧进程原命令与环境：`.artifacts/m1/p8/8441-before.txt`
- 成功输出 `ROLLBACK OK: pre-M1-A 8441 is healthy`；失败看 `.artifacts/m1/p8/rollback.log`
- 回滚会**丢弃 2026-12-04 21:20 之后写入 8441 库的全部数据**（M1-A 与 M1-B 的冒烟任务）
- 回滚后的 8441 是 `c3f063f` 代码：无 `PIVOT_ADMIN_TOKEN`（admin 回到默认 `test-admin-token`）、无 Magpie 凭据（主脑不可用）
- 该脚本只做过 `bash -n` 语法检查，**未实跑**

只想重启主树常驻栈、不恢复库：

```bash
cd /data/workspace/TencentProject/pivot2
bash scripts/local-stack.sh down && bash scripts/local-stack.sh up
```

## 4. 已知风险

| # | 风险 | 影响 | 现状 / 缓解 |
| --- | --- | --- | --- |
| R1 | 主脑对「分析 / 比较附件」倾向自己回答，不派 Worker | 任务不经 Worker，没有产物与证据 | 用「请派后台 Worker…」措辞；根因是 `agent/rules/routing.md` 的附件规则与实际投影不符，需改提示词并重跑 21 组离线评测（未做） |
| R2 | Worker 只接 `readonly`；主脑仍能看到 4 个插件 | 若主脑派了 `code-change` / `external-publish` / `ide-review-sync`，Worker 拒收，任务变 `failed`（blocker=「本 Worker 仅执行 readonly 任务」） | 配置层无法收窄插件（`scripts/dev_server.py` 写死 `root_dir`）；重新派单即可 |
| R3 | Worker 子进程与宿主同 uid，且继承 `ANTHROPIC_*` / `CLAUDE_CODE_*`（含 `ANTHROPIC_AUTH_TOKEN`） | 子进程可读其他 Job 的工作区与附件目录 | 已知（H4 未达标，M3 治理）；只读工具白名单 + `--permission-prompts none` 挡住了写操作，挡不住读 |
| R4 | Worker 被 SIGKILL 后子进程 `claude -p` 成为孤儿继续跑 | 占资源；其事件因 fencing 过期被拒 | 本次约 30 秒后自行退出；未做 `PR_SET_PDEATHSIG` |
| R5 | 产物未绑 `fencing_token`；结论判定是词表规则 | 同一 Job 重试后旧租约产物仍可被引用；词表外的敷衍结论挡不住 | 继承自 M0 的已知风险 |
| R6 | ~~8441 的 admin token 是默认值 `test-admin-token`~~ | 本机回环内任何进程都能发配对码 | **已修（M1-B）**：`local-stack.sh up` 生成 32 字节随机值落 `~/.config/pivot2/admin-token`（0600），8441 以 `PIVOT_ADMIN_TOKEN` 读入；实测无令牌 401、旧默认令牌 401、新令牌 200 |
| R7 | 本卡只验证了本机回环；公网 `/pivot2/` 走 nginx 到同一 8441 | — | 公网 `pivot2/`、`pivot2/api/health`、同源 workbench API 均 200；未做多机、未做真实用户鉴权 |
| R8 | ~~`wip/m1-loop` 未合并、未推送；主树 `pivot2` 仍是旧代码~~ | 主树直接跑 `scripts/dev_server.py` 不会带上本卡修复 | **已修（M1-B）**：merge `c99e15f` 已入主树；8441 与 Worker 由 `local-stack.sh` 从主树常驻；`wip/m1-loop` 分支与 worktree 已删。仍**未推送** |

## 5. 证据在哪

- 验证文档（每阶段结论、task_id、事件序列、产物、耗时、token）：`docs/m1-loop-verification.md`
- P4 任务证据与报告：`.artifacts/m1/p4/`
- P5 演练证据：`.artifacts/m1/p5/`
- P6 截图（1440 / 390 × 任务墙 / 详情 × 进行中 / 完成）：`.artifacts/m1/p6/`
- P8 切流证据（进程快照、dump、回滚脚本、日志）：`.artifacts/m1/p8/`
- 门禁日志：`.artifacts/m1/done-p7.log`（`DONE 8/8`）
- M1-B 证据（合并门禁、切换前后快照、冒烟、残留进程清单）：`.artifacts/m1b/`
  - `.artifacts/m1b/done-merge.log`（合并后 `DONE 8/8`）、`.artifacts/m1b/done-final.log`（收尾提交后 `DONE 8/8`）
  - `.artifacts/m1b/switch-before.txt`、`.artifacts/m1b/smoke-task.json`、`.artifacts/m1b/smoke-report.md`
  - `.artifacts/m1b/stray-postgres.txt`
