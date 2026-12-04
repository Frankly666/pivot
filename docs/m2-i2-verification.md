# M2-I2 · 合并 M2-0（卡片动作协议 + 类型化契约）并重启 8441 · 验收

- 仓库 `/data/workspace/TencentProject/pivot2`，分支 `feat/console-visual-restoration`
- 角色：集成者。只合 `wip/m2-0`（`ab4d6e6`）；未碰 `wip/w0` 及其 worktree
- 开工前置：主树 HEAD `d505380`、`git status --porcelain -uall` 为空

## 提交

| commit | 内容 |
| --- | --- |
| `73cf535` | `merge: M2-0 card actions and typed contract (wip/m2-0)`（`--no-ff`，父 `d505380` + `ab4d6e6`，11 文件，无冲突） |
| `15a7205` | `chore(governance): raise pivot_app budget 2000 -> 2500`（**只**改 `scripts/shape_budget.json` 一行） |
| 本次收尾提交 | `chore(m2): ship card actions and the typed contract`（BOARD / AGENT_CONTEXT / ADR-0004 / 本文件） |

## 步骤与实测

| 步骤 | 结果 |
| --- | --- |
| 1 记录 PID、主树干净 | 8441 PID `3298030`、Worker PID `3298109`；`git status --porcelain -uall` 为空（`.artifacts/m2i2/step1-before.log`） |
| 2 合并 | `git merge --no-ff wip/m2-0` 一次成功，零冲突（`.artifacts/m2i2/step2-merge.log`）；合并后 `pivot_app` 实测 **2434** 行 |
| 3 预算提交 | `scripts/shape_budget.json` 仅 `pivot_app` 2000 → 2500；`core_total` 8000 与其余预算不动（`.artifacts/m2i2/step3-budget.log`） |
| 4 门禁 | 临时干净树 `pivot2-wt/_m2i2-gate`（detached `15a7205`）跑 `bash scripts/done.sh` → **`DONE 8/8`**、`shape violations: 0`；`pivot_app` 2017 行；日志 `.artifacts/m2i2/done-merge.log`。临时树已 `git worktree remove` |
| 5 备份与重启 | `pg_dump --format=custom pivot2_dev` → `.artifacts/m2i2/pivot2_dev-before.dump`（122,934 B）；`local-stack.sh down → up → status` 成功（`.artifacts/m2i2/step5-stack.log`） |
| 6 上线实测 | 见下节，a/b/c/d/e 全部通过 |
| 7 文档 | 本文件 + `docs/BOARD.md` + `AGENT_CONTEXT.md`；`docs/adr-0004-card-actions.md` 状态 Proposed → **Accepted** |
| 8 收尾卡树 | `pivot2-wt/m2-0` 的 `.artifacts/` 门禁日志已拷到主树 `.artifacts/m2-0/`；`scripts/wt.sh rm m2-0` 成功 |

> 说明：门禁日志里 `pivot_app` 报 2017 行、`check_shape` 统计口径与 `find | wc -l` 的 2434 不同（前者按 `check_shape.py` 的计数规则，后者含全部 `.py`）。两种口径下 2500 上限都成立。

## 6a · 真实入口验收（只读）

- 入口：本机 nginx 的 `https://franklynxu-any82.devcloud.woa.com/pivot2/`，不是 vite dev
- 脚本：`.artifacts/m2i2/acceptance.py`（M2-I1 同款），结果 `.artifacts/m2i2/step6a-acceptance.log`，截图 `.artifacts/m2i2/shots/`
- 结论：**37/37 通过**

| 项 | 1440×900 | 390×844 |
| --- | --- | --- |
| 任务墙 / 已完成卡详情 / 展开对话 / 设置（浅 + 深） | 零横向溢出 | 零横向溢出 |
| `console.error` / `pageerror` | 0 | 0 |
| 非 2xx 请求 | **0 条** | **0 条** |

- **类型化响应未让历史数据报 500**：`response_model` 全量补齐后，快照里 50 个任务、20 张已完成卡、12 个回合全部正常渲染，无一条 4xx/5xx。

## 6b · `GET /api/v1/user/snapshot` 的 `actions`

- 快照 `.artifacts/m2i2/snapshot.json`：50 个任务，**全部带 `actions` 键**（缺失 0 个）
- 状态分布：`done` 40 / `cancelled` 9 / `failed` 1
- **30 个 done 的 research 任务全部带 `followup:0`「据此再深挖」**

各状态动作样例（库内实际存在的三种终态）：

`done`（research，`tsk_8d1bb6b7ce9f4c`）

```json
[
  {"id": "followup:0", "kind": "followup", "label": "据此再深挖", "tone": "default"},
  {"id": "link:7f10f6500252", "kind": "link", "label": "读取 /data/workspace/TencentProject/pivot2.md",
   "tone": "default",
   "href": "/api/v1/user/artifacts/7f10f65002525baa850c5bda9781020a536285524f2930defe170c4c93d7a4ca"}
]
```

`queued`（6d 新建的 followup 子任务 `tsk_db381ac8e2bb45`，建出瞬间的 `actions`）

```json
[{"id": "cancel", "kind": "command", "label": "中断", "tone": "danger",
  "confirm": "确定中断这个任务？已产生的中间结果不会保留。"}]
```

`cancelled`（`tsk_049e0bb8fbc543`）/ `failed`（`tsk_4f93e78930b946`）

```json
[]
```

**未取到的样例**：`working` 与 `waiting`。

- `working`：6d 的任务从 `queued` 到 `done` 只有约 30 秒，轮询间隔内未抓到 `working` 快照；按 ADR-0004 §2，`working` 与 `queued` 同属「未终态」，动作集相同（`cancel`）。
- `waiting`：库里 `state=waiting` 的任务为 0；快照里唯一的未决门禁 `gat_8215787e571d4f`（`clarify`）`task_id` 为空，是**会话级**门禁，不挂任务，因此不产生任务级 `gate:` 动作。`waiting` 的门禁动作样例见 `docs/m2-0-verification.md` §2（卡树单测构造），本轮未在现网复现。

## 6c · 过期动作返回 409

- 目标：`tsk_8d1bb6b7ce9f4c`（`done`），其 `actions` = `followup:0` + `link:…`，**不含 `cancel`**
- 请求：`POST /api/v1/user/tasks/tsk_8d1bb6b7ce9f4c/actions/cancel`，body `{"command_id":"m2i2-6c-cancel-1796406909"}`
- 响应：**HTTP 409**，`{"detail":"按钮已过期，请刷新"}`
- 任务不变：调用前后 `state=done`、`iteration=1`、`updated_at=2026-12-05T01:20:59.041733+08:00`（早于本次调用）、`actions` 与 `latest_result` 逐字相同

## 6d · 真实执行 1 次 followup（只做这 1 次）

- 目标：`tsk_469272a455fd48`（`done`，research，「列出 t1-scratch 待办事项」）
- 请求：`POST /api/v1/user/tasks/tsk_469272a455fd48/actions/followup:0`，`command_id=m2i2-6d-followup-1796406945` → **HTTP 200**
- 基线：任务总数 85；worker 侧 `claude -p` 进程数 0

| 核对项 | 结果 |
| --- | --- |
| 新任务 `after_task_id` | `tsk_db381ac8e2bb45` 的 `after_task_id = tsk_469272a455fd48` ✅（`parent_task_id` 为空，符合 ADR「followup 用 `after_task`」） |
| 权限档 / 插件 | `plugin=research`、`access=readonly`（取目标插件 manifest） |
| 真 Worker 领单 | 事件表 `job_leased` 1 次；`01:55:51` 起 `working`，`01:56:21` 结案 `done`，约 30 秒 |
| 带证据结案 | `artifact_registered` 1 次；`GET /api/v1/user/artifacts/e85d385ca30e…` = 200 / 96 B，内容 `t1-scratch 待办事项共 1 项：12 月中旬前完成全量发布评审。`（`.artifacts/m2i2/step6d-artifact.md`） |
| `completed` 只出现 1 次 | 事件统计：`task_created` 1 / `job_leased` 1 / `heartbeat` 6 / `progress` 8 / `artifact_registered` 1 / **`completed` 1** ✅ |
| 无残留 `claude -p` | 结案后 worker 侧 `claude -p` 进程数 **0**；worker PID `3515717` 无子进程 ✅ |

## 6e · Worker 心跳

`m1-worker-8441`（`wrk_6d83126360e8`）连续 5 次采样，`last_seen_at` 全部递增（5 秒心跳）：

```
01:56:39.219761 → 01:56:45.275003 → 01:56:51.329399 → 01:56:57.384182 → 01:57:03.447813
```

（`.artifacts/m2i2/step6e-heartbeat.log`）

## 运行状态前后

| 项 | 开工前 | 收尾后 |
| --- | --- | --- |
| 8441 PID | `3298030` | `3515504` |
| Worker PID | `3298109` | `3515717` |
| `pivot2_dev` | — | 已 `pg_dump` 备份（`.artifacts/m2i2/pivot2_dev-before.dump`） |
| 任务总数 | 85 | 86（6d 新增 1 个 followup 子任务） |
| `frontend/dist` | 未动 | 未动（本轮前端不变，未在主树 build） |

未改 nginx 与 `/etc`，未 push，未用 `volcengine/*`，未打印令牌 / PIN / 会话 / VNC 密码。

## 回滚（已写清，未实跑）

```bash
cd /data/workspace/TencentProject/pivot2

# 1) 停栈
bash scripts/local-stack.sh down

# 2) 回滚两个提交（先预算，后合并）
git revert --no-edit 15a7205                      # 预算 2500 -> 2000
git revert -m 1 --no-edit 73cf535                 # 撤销 M2-0 合并

# 3) 恢复库到本轮重启前（会丢弃 dump 之后写入的全部数据）
PGBIN="$PWD/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"
SOCK="$PWD/.artifacts/pgdata_dev"
"$PGBIN/pg_restore" --host="$SOCK" --port=5432 --username=postgres \
  --dbname=pivot2_dev --clean --if-exists --no-owner \
  .artifacts/m2i2/pivot2_dev-before.dump
# 若报 cannot be run as root：加 setpriv --reuid=1000 --regid=1000 --clear-groups env HOME=/tmp 前缀

# 4) 起栈
bash scripts/local-stack.sh up && bash scripts/local-stack.sh status
```

`frontend/dist` 本轮未动，无需回滚静态包。`git revert -m 1 73cf535` 之后需重跑 `bash scripts/done.sh` 确认 `DONE 8/8`（预算回退到 2000 后 `pivot_app` 回到合并前口径）。

## 需决策（只写不做）

| # | 事项 |
| --- | --- |
| 1 | `pivot_app` 预算已从 2000 提到 2500（实测 2017 / 2500，余 483 行）。M2-0 验收文档 §5.3 建议的另一条路——把 `pivot_app/api/user.py` 的 DTO 壳移到独立模块——未做，仍可作为后续减债项 |
| 2 | `waiting` 态的门禁动作未在现网复现（库内无 `waiting` 任务，唯一未决门禁是会话级 clarify）。若要在现网取证，需另开一次会产生 `waiting` 任务的操作 |
| 3 | followup 的 `{result}` 只取 80 字折叠结论（M2-0 §5.2），本轮 6d 的新任务 goal 里「已知结论」即被截断的版本；完整结论是否进 followup 的 Job 信封，仍待另开卡 |
| 4 | `wip/w0`（worktree `pivot2-wt/w0`）本轮未碰，仍在途 |
