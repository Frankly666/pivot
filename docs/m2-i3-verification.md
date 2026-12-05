# M2-I3 · 合并 M2-2 + ADR-0005，W-2 实测失败后回滚 · 验收

- 仓库 `/data/workspace/TencentProject/pivot2`，分支 `feat/console-visual-restoration`
- 角色：集成者。合了 `wip/m2-2` 与 `wip/w0`；`wip/w2` 合入后 8c 未派单，已回滚
- 开工前置：主树 HEAD `426fc55`、`git status --porcelain -uall` 为空
- 未改 nginx / `/etc`，未 push，未用 `volcengine/*`，未打印令牌 / PIN / 会话 / VNC 密码
- 未碰 `wip/k1`、`wip/w1a`、`wip/m2-3` 及其 worktree

## 结论

| 项 | 状态 |
| --- | --- |
| 前端证据视图 | **已上线**。`/pivot2/` 是 M2-2 的包（`frontend/dist` → `index-BN-qjChm.js`） |
| ADR-0005 | **Accepted**，5 条裁决已写入 |
| `pivot_worker` 预算 | 2200 → **2600**（`core_total` 仍 8000） |
| Worker v2 守护 | **未上线**。合并后 8c 两次都没派单，已回滚。子进程仍继承操作员的模型环境 |

## 提交

| commit | 内容 | 是否在 HEAD 上 |
| --- | --- | --- |
| `e9da6a3` | `merge: M2-2 evidence in the task detail (wip/m2-2)` | 是 |
| `7ea5f2e` | `merge: ADR-0005 worker system v2 (wip/w0)` | 是 |
| `1374103` | ADR 状态改为 Accepted，补 5 条裁决 | 是 |
| `a4efdbd` | `pivot_worker` 预算 2200 → 2600 | 是 |
| `3a75719` | `merge: W-2 … (wip/w2)`（含接线 `31eb3c3`） | 否，已 revert |
| `b58eefc` | revert `3a75719`（8c 第一次失败） | 是 |
| `401cade` / `d7d4fe1` | 补上指定文案的 `513f92e` 后重试 | 否，已 revert |
| `9bff545` / `79cca32` | 第二次回滚，工作树回到 `b58eefc` | 是 |

`513f92e` 的提交说明是指定的 `fix(w2): wire the child env whitelist into the host`。它只改了 `docs/w2-verification.md`（+26/−6），代码与 `31eb3c3` 相同。等它出现时，代码已经合过并因 8c 失败回滚过一次。

## 步骤

| 步骤 | 结果 |
| --- | --- |
| 1 PID / 干净 | 8441 `3515504`，Worker `3515717`；主树干净（`.artifacts/m2i3/step1-before.log`） |
| 2 合 M2-2 | 无冲突。临时树 `_m2i3-gate`（detached `e9da6a3`）门禁第 3 次 **`DONE 8/8`**（`.artifacts/m2i3/done-merge.log`）。前两次 7/8：临时 postgres 在 teardown 时关掉连接，单独重跑 unit 全绿（`.artifacts/m2i3/unit-rerun.log`） |
| 2 构建 | 同一临时树 `npm run build` 成功。旧 dist → `.artifacts/m2i3/dist-before.tgz`（99,938 B），原子替换 `frontend/dist`，**未 reload nginx** |
| 3 真实入口 | 见下节。通过，未回滚 dist |
| 4 合 ADR | 无冲突。状态改为 Accepted，裁决行已补 |
| 5 预算 | 只改 `scripts/shape_budget.json` 一行 |
| 6 等 W-2b | 先等到 `31eb3c3`（说明不是指定那句，但 `host._spawn` 已接 `build_child_env`）。指定那句的 `513f92e` 在第一次回滚之后才出现，只改文档 |
| 7 合 W-2 | 无冲突。临时树 detached `3a75719` 门禁 **`DONE 8/8`**（`.artifacts/m2i3/done-w2.log`，`pivot_worker` 2061/2600，`core_total` 6109/8000） |
| 8a | dump 152,461 B → `.artifacts/m2i3/pivot2_dev-before.dump`。TOML 备份 `.artifacts/m2i3/pivot2.toml.before`。本机 Magpie `127.0.0.1:3425` 无令牌也能 200，所以 **省略 `gateway_token_file`**（子进程用固定非秘密占位）。加上 `gateway_url`、`allowed_access = ["readonly"]`；`executors` 原来就有 |
| 8b | `down → up → status` 成功。8441 `1600461`，Worker `1600644`，`/api/health` 200 |
| 8c | **失败**，见下节。已回滚 |
| 8d–8f | 没有派单，没有 `claude -p`，未做 |

## 3 · 真实入口

入口：`https://franklynxu-any82.devcloud.woa.com/pivot2/`，不是 vite。

| 脚本 | 结果 |
| --- | --- |
| `.artifacts/m2i3/acceptance.py`（M2-I1 同款） | **37/37**。1440×900 与 390×844，浅色与深色。零横向溢出、零 `console.error`、零非 2xx（`.artifacts/m2i3/step3-acceptance.log`） |
| `.artifacts/m2i3/shots.py` | 指向真实入口，**模拟场景跳过**。真实数据 **148/148**（`.artifacts/m2i3/step3-shots.log`） |

已删报告那条 404 单列：任务 `tsk_30f52d9d7d2744` 的产物行还在，blob 已删，内核返回 404。4 个视口各 1 条 404，浏览器各打 1 条 `console.error`。脚本断言后剔除。其余请求没有非 2xx，`acceptance.json` 里 `errors` 与 `non2xx` 都是空。

## 8c · 失败（两次，同一句话）

只发了这一句，发了两次（第一次合入后，第二次补上 `513f92e` 之后）：

`读一下 /data/workspace/TencentProject/pivot2/.artifacts/m1/scratch/t8-smoke.md，负责人是谁`

| 次 | turn | 结果 |
| --- | --- | --- |
| 1 | `trn_385ae909e8e24ab3`（`m2i3-8c-1796410000`） | 主脑续答已完成任务 `tsk_8d1bb6b7ce9f4c`，回复里有「负责人是周铭」。没有新任务，没有 `job_leased`，Worker 下没有 `claude -p` |
| 2 | `trn_4354a4cd6180445c`（`m2i3-8c2-1796411000`） | 同样续答 `tsk_8d1bb6b7ce9f4c`，同样没有派单 |

这句话和库里那条已完成任务是同一句（2026-12-05 01:20 派过单并答对）。主脑这次选择续答，而不是再派一个只读任务。8d 要求的子进程环境因此读不到。

这不是 W-2 代码把子进程环境接错。门禁是绿的，栈也起来了。失败点是「这一条真实消息没有走出派单」。按卡面要求，8c 失败就回滚，不改提示词、不换一句话再试。

## 回滚（已执行）

```bash
cd /data/workspace/TencentProject/pivot2
bash scripts/local-stack.sh down
cp -a .artifacts/m2i3/pivot2.toml.before .artifacts/m1/worker-8441/pivot2.toml
git revert -m 1 --no-edit 3a75719    # b58eefc，第一次
# 补文档后再试仍失败：
git revert -m 1 --no-edit d7d4fe1    # 9bff545
git revert --no-edit 401cade         # 79cca32
bash scripts/local-stack.sh up
```

回滚后：8441 `1657210`，Worker `1657463`，`/api/health` 200，`m1-worker-8441` 的 `last_seen_at` 在刷新。TOML 与开工前相同（无 `gateway_url`）。`pivot_worker/env.py` 不在主树。

库没有还原。两次失败只多了两条 user/assistant 消息，没有新任务。dump 在 `.artifacts/m2i3/pivot2_dev-before.dump`。若要回到重启前的库：

```bash
PGBIN="$PWD/.venv/lib/python3.11/site-packages/pgserver/pginstall/bin"
SOCK="$PWD/.artifacts/pgdata_dev"
setpriv --reuid=1000 --regid=1000 --clear-groups env HOME=/tmp \
  "$PGBIN/pg_restore" --host="$SOCK" --port=5432 --username=postgres \
  --dbname=pivot2_dev --clean --if-exists --no-owner \
  .artifacts/m2i3/pivot2_dev-before.dump
```

前端不回滚。证据视图留在 `/pivot2/`。若要回到 M2-I2 的包：

```bash
mv frontend/dist frontend/dist.bad
tar -xzf .artifacts/m2i3/dist-before.tgz -C frontend
```

nginx 直接 alias 该目录，不需要 reload。

## PID

| 时点 | 8441 | Worker |
| --- | --- | --- |
| 开工 | `3515504` | `3515717` |
| 8b 第一次拉起 | `1600461` | `1600644` |
| 第一次回滚后 | `1627134` | `1627316` |
| 第二次拉起（补 `513f92e`） | `1633503` | `1633643` |
| 收尾（第二次回滚后） | `1657210` | `1657463` |

## 变量名清单

8d 没执行：两次都没有 Worker 拉起的 `claude -p`，没有 `/proc/<pid>/environ` 可读。不列名字。

## 卡树

`wip/m2-2` 与 `wip/w0` 已合入，worktree 与分支已删。`wip/w2` 保留（代码已回滚，分支还在）。`wip/k1` 未碰。
