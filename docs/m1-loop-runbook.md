# M1-A Runbook · 在 /pivot2/ 亲手验收

> 适用状态：8441 已跑 `wip/m1-loop` 代码（P8 切流完成，冒烟通过）。分支未合并、未推送。

## 0. 现在跑着什么

| 组件 | 位置 | 说明 |
| --- | --- | --- |
| 控制面 8441 | PID 见 `ss -ltnp \| grep :8441`；日志 `.artifacts/m1/p8/new-8441.log` | 本工作树代码，库 = 主树 `.artifacts/pgdata_dev` 的 `pivot2_dev`（已迁到 `0002`） |
| 真 Worker | `python -m pivot_worker run --config .artifacts/m1/worker-8441/pivot2.toml` | `m1-worker-8441`，只接 `access=readonly` |
| 前端 | 公网 `https://franklynxu-any82.devcloud.woa.com/pivot2/`（nginx → 主树 `frontend/dist`） | 本卡未改前端源码 |
| 隔离栈 58549 | `.artifacts/pgdata_m1` | P1–P6 的演练栈，可随时停 |

主脑模型：库内设置（当前 `workbuddy/hy4flash`），经本机 Magpie `127.0.0.1:3425`。
Worker 模型：`workbuddy/kimi-k3.1-pro`，备选 `workbuddy/minimax-m4`。

## 1. 亲手验收 3 个任务

打开 `https://franklynxu-any82.devcloud.woa.com/pivot2/`。顶栏应显示「在线」；若显示「无阻塞」旁的模型名与本节一致即可。

### 任务 A · 从 scratch 读资料（不带附件）

1. 在底部输入框输入（把 `<树>` 换成 `/data/workspace/TencentProject/pivot2-wt/m1-loop`）：

   ```text
   请派后台 Worker 做只读调研：读取 <树>/.artifacts/m1/scratch/t1-scratch.md，汇总蓝鲸项目 11 月下旬到 12 月初的进展，并列出仍然待办的事项。
   ```

2. 预期：主脑回「我理解为「…」，已派给 `research`」；任务墙「后台运行中」出现卡片，摘要随工具调用变化（`调用工具 Read: …`）。
3. 约 15–60 秒后卡片移到「最近已完成」，显示结论与一个产物链接（`.md`）。点开可看完整报告。
4. 点卡片打开详情：状态「已完成」、权限 `readonly`、任务产物可下载。

### 任务 B · 带附件

1. 点输入框的附件按钮，上传 `<树>/.artifacts/m1/scratch/t2-attachment.txt`（或任意 `text/plain`、`text/markdown`、PNG、JPEG，≤8 MiB）。
2. 输入：

   ```text
   把这份供应商报价单交给后台 Worker 做只读分析：按总成本与保修条件比较 A、B、C 三家，给出推荐并说明理由。
   ```

3. 预期：同样派给 `research`；Worker 会 `Glob` / `Read` 受控附件目录里的 `input-1.txt`；结论给出三家总价与推荐。

### 任务 C · 故障时间线

1. 输入：

   ```text
   请派后台 Worker 做只读调研：读取 <树>/.artifacts/m1/scratch/t3-incident.md，按时间线梳理这次 checkout-api 故障的经过，并指出尚未解决的风险。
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

## 2. Worker 启停

```bash
cd /data/workspace/TencentProject/pivot2-wt/m1-loop
export XDG_RUNTIME_DIR=/run/pivot2-runtime   # 必须，且目录权限 700

# 查看
ps -eo pid,etime,cmd | grep '[p]ivot_worker run'

# 停（SIGTERM，Worker 会自己退出循环）
kill <pid>

# 启（常驻）
setsid nohup env PYTHONPATH=$PWD .venv/bin/python -u -m pivot_worker run \
  --config $PWD/.artifacts/m1/worker-8441/pivot2.toml \
  >> .artifacts/m1/worker-8441/worker.log 2>&1 < /dev/null &

# 只跑一次（有单就执行，没有就返回）
PYTHONPATH=$PWD .venv/bin/python -m pivot_worker run --config $PWD/.artifacts/m1/worker-8441/pivot2.toml --once
```

Worker 被杀掉不会丢任务：租约 120 秒过期后任务退回 `queued`（`等待重试`），Worker 重启后自动重领。
最多重试 3 次（退避 30s / 120s），之后任务 `failed`。

**重新配对**（库被恢复、或换了控制面时）：

```bash
B=http://127.0.0.1:8441
JC=$(curl -s -X POST $B/api/v1/admin/join-codes -H 'content-type: application/json' \
     -H 'X-Admin-Token: test-admin-token' -d '{"ttl_s":600,"uses":1}' | python3 -c "import json,sys; print(json.load(sys.stdin)['join_code'])")
PYTHONPATH=$PWD .venv/bin/python -m pivot_worker enroll --server $B --join-code "$JC" \
  --name m1-worker-8441 --state-dir $PWD/.artifacts/m1/worker-8441/state
```

凭据写在 `.artifacts/m1/worker-8441/state/enrollment.json`（0600），不会打印到终端。

## 3. 回滚 8441

一键回滚（停 8441 → 用切流前的 dump 恢复 `pivot2_dev` → 按原命令拉起旧主树进程 → 健康检查）：

```bash
bash /data/workspace/TencentProject/pivot2-wt/m1-loop/.artifacts/m1/p8/rollback-8441.sh
```

- 备份：`.artifacts/m1/p8/pivot2_dev-before.dump`（71 KB，2026-12-04 21:20，切流前）
- 旧进程原命令与环境：`.artifacts/m1/p8/8441-before.txt`
- 成功输出 `ROLLBACK OK: old 8441 is healthy`；失败看 `.artifacts/m1/p8/rollback.log`
- 回滚会**丢弃切流后写入 8441 库的数据**（包括本卡在 8441 上做的冒烟任务）

只想重启本卡代码、不恢复库：

```bash
kill <8441 pid>
cd /data/workspace/TencentProject/pivot2-wt/m1-loop
export XDG_RUNTIME_DIR=/run/pivot2-runtime
setsid nohup env PYTHONPATH=$PWD PIVOT_MAGPIE_URL=http://127.0.0.1:3425 PIVOT_MAGPIE_TOKEN=pivot-local-loopback \
  PIVOT_MODEL_CONSOLE_MODE=same-origin PIVOT_MODEL_CONSOLE_BACKEND=http://127.0.0.1:3430 \
  PIVOT_MODEL_CONSOLE_KEY_FILE=/root/.config/dsh-stack/magpie-web.key \
  .venv/bin/python -u scripts/dev_server.py --pgdata /data/workspace/TencentProject/pivot2/.artifacts/pgdata_dev --port 8441 \
  > .artifacts/m1/p8/new-8441.log 2>&1 < /dev/null &
```

## 4. 已知风险

| # | 风险 | 影响 | 现状 / 缓解 |
| --- | --- | --- | --- |
| R1 | 主脑对「分析 / 比较附件」倾向自己回答，不派 Worker | 任务不经 Worker，没有产物与证据 | 用「请派后台 Worker…」措辞；根因是 `agent/rules/routing.md` 的附件规则与实际投影不符，需改提示词并重跑 21 组离线评测（未做） |
| R2 | Worker 只接 `readonly`；主脑仍能看到 4 个插件 | 若主脑派了 `code-change` / `external-publish` / `ide-review-sync`，Worker 拒收，任务变 `failed`（blocker=「本 Worker 仅执行 readonly 任务」） | 配置层无法收窄插件（`scripts/dev_server.py` 写死 `root_dir`）；重新派单即可 |
| R3 | Worker 子进程与宿主同 uid，且继承 `ANTHROPIC_*` / `CLAUDE_CODE_*`（含 `ANTHROPIC_AUTH_TOKEN`） | 子进程可读其他 Job 的工作区与附件目录 | 已知（H4 未达标，M3 治理）；只读工具白名单 + `--permission-prompts none` 挡住了写操作，挡不住读 |
| R4 | Worker 被 SIGKILL 后子进程 `claude -p` 成为孤儿继续跑 | 占资源；其事件因 fencing 过期被拒 | 本次约 30 秒后自行退出；未做 `PR_SET_PDEATHSIG` |
| R5 | 产物未绑 `fencing_token`；结论判定是词表规则 | 同一 Job 重试后旧租约产物仍可被引用；词表外的敷衍结论挡不住 | 继承自 M0 的已知风险 |
| R6 | 8441 的 admin token 是默认值 `test-admin-token`（旧进程未设 `PIVOT_ADMIN_TOKEN`） | 本机回环内任何进程都能发配对码 | 仅本机回环监听；生产前必须改随机值（`install.sh` 已改为随机值，但 8441 是手工起的） |
| R7 | 本卡只验证了本机回环；公网 `/pivot2/` 走 nginx 到同一 8441 | — | 公网 `pivot2/`、`pivot2/api/health`、同源 workbench API 均 200；未做多机、未做真实用户鉴权 |
| R8 | `wip/m1-loop` 未合并、未推送；主树 `pivot2` 仍是旧代码 | 主树直接跑 `scripts/dev_server.py` 不会带上本卡修复 | 合并由你授权；8441 当前跑的是本工作树 |

## 5. 证据在哪

- 验证文档（每阶段结论、task_id、事件序列、产物、耗时、token）：`docs/m1-loop-verification.md`
- P4 任务证据与报告：`.artifacts/m1/p4/`
- P5 演练证据：`.artifacts/m1/p5/`
- P6 截图（1440 / 390 × 任务墙 / 详情 × 进行中 / 完成）：`.artifacts/m1/p6/`
- P8 切流证据（进程快照、dump、回滚脚本、日志）：`.artifacts/m1/p8/`
- 门禁日志：`.artifacts/m1/done-p7.log`（`DONE 8/8`）
