# Pivot2 · 当前事实快照（AGENT_CONTEXT）

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-06 |
| 仓库 | `/data/workspace/TencentProject/pivot2`（独立 git 仓库，未 push） |
| 分支 | `feat/console-visual-restoration` |
| HEAD | `6c131ca`（XB 基线：`--no-ff` 合并 `wip/u1`；U1 官方契约源码为主树唯一基线，`wip/m2-3` 冻结）；`79cca32`（M2-I3：W-2 合并已回滚，常驻 Worker 仍是旧守护）；`a4efdbd`（M2-I3：`pivot_worker` 预算 2200→2600）；`1374103`（M2-I3：ADR-0005 Accepted）；`e9da6a3`（M2-I3：merge `wip/m2-2` 证据视图，已上 `/pivot2/`）；`15a7205`（M2-I2：预算 `pivot_app` 2000→2500）；`73cf535`（M2-I2：merge `wip/m2-0`，已上线）；`d505380`（M2-I1 收尾）；`402c27f`（M2-I1：merge `wip/m2-ui` 新总控台）；`7e111f1`（M1 收口）；merge `960814c`（M1-F M1 收口小修并上线，2026-12-05）/ merge `9884514`（M1-D Worker 稳定性）/ merge `3799eaf`（M1-C 一句话派单）/ merge `c99e15f`（M1-A 真闭环已合入主树）/ 里程碑 `dd0a08c`（硬化）/ `b0856bf`（治理）。未 push |
| 形态 | `pivot_ai` + `pivot_loop` + `pivot_ledger` (9 表) + `pivot_tools` + `pivot_app` + `pivot_worker` + `frontend` (总控台) |
| 开发端口 | `127.0.0.1:8441`，**由 `scripts/local-stack.sh` 从主树常驻**（连接独立库 `pivot2_dev`；未触碰旧系统 `8421` / nginx / 67 / Mac / 企微）。运维：`bash scripts/local-stack.sh up\|down\|status`；pid 与日志在 `.artifacts/local-stack/`；环境 `~/.config/pivot2/local-stack.env`（0600）；admin 令牌 `~/.config/pivot2/admin-token`（0600，32 字节随机值，值不入库、不打印） |
| XB 基线 | 2026-12-06：`merge-tree` clean → merge `6c131ca`；临时树 `DONE 8/8` + shape 0 + `npm run build` 指纹与现网 `frontend/dist` 逐文件一致；现网 `dist` 指纹 `index-DPj_aEji.js` / `index-Cl9_zcZL.css`；`wip/m2-3` 与 U1 分叉 10 文件已冻结；`8441` PID `1657210`、Worker `1657463` 不变。见 `docs/xb-verification.md` |
| 门禁 | `bash scripts/done.sh` → `DONE 8/8`（XB：`.artifacts/xb-done.log`、`.artifacts/xb-build.log`），`shape violations: 0`（M2-I2 合并后：`.artifacts/m2i2/done-merge.log`，`pivot_app` 2017 / 预算 2500；M2-I1：`.artifacts/m2i1/done-merge.log`；M1-F：`.artifacts/m1f/done-merge.log`；M1-E：`.artifacts/m1e/done-route.log`、`.artifacts/m1e/done-worker.log`、`.artifacts/m1e/done-final.log`） |
| 里程碑 | M0 完成（`dd0a08c` / `b0856bf`）；**M1 已收口**（merge `c99e15f` / `3799eaf` / `9884514` / `960814c`，runbook 见 `docs/m1-loop-runbook.md`，集成验证见 `docs/m1-integration-verification.md`，收口见 `docs/m1-fix-verification.md`）；**m2-ui 已合并上线**（M2-I1，merge `402c27f`，见 `docs/m2-i1-verification.md`）；**M2-0 契约已合并上线**（M2-I2，merge `73cf535`，见 `docs/m2-i2-verification.md`）；M2 进行中，见 `docs/ROADMAP.md` |
| 卡片动作协议 | **已上线**（2026-12-05，M2-I2）：`pivot_app/actions.py` 纯函数 `derive_actions` 是唯一出口，`GET /tasks`、`/tasks/{id}`、`/snapshot` 与全部 SSE `task` 事件都带 `actions[]`（`cancel` / `gate:<id>:<decision>` / `followup:<i>` / `link:<sha12>`）；通用执行入口 `POST /api/v1/user/tasks/{task_id}/actions/{action_id}`，body `{command_id, text?}`，不在重算动作列表里 → `409`「按钮已过期，请刷新」；`/api/v1/user/*` 全部路由已补 `response_model`，契约快照 `docs/contracts/openapi.json`（漂移即红）；`plugins/research/plugin.yaml` 新增 done 后「据此再深挖」followup。ADR `docs/adr-0004-card-actions.md` 状态 **Accepted** |
| 预算 | `scripts/shape_budget.json`：`pivot_app` 2000 → **2500**（M2-I2 裁决，动作协议与后续执行机接口都在 `pivot_app`）；`core_total` 8000 不变，其余包与前端预算不动 |
| 预算（M2-I3） | `pivot_worker` 2200 → **2600**（`a4efdbd`，低权 uid 隔离还要加进 `pivot_worker`）；`core_total` 8000 不变 |
| `/pivot2/` 证据视图 | **已上线**（2026-12-05，M2-I3，merge `e9da6a3`）：详情有进度时间线、报告内联、轻量 Markdown。真实入口 37/37 + M2-2 真实数据 148/148。旧包 `.artifacts/m2i3/dist-before.tgz` |
| Worker v2 | **未上线**。W-2 曾合入（`3a75719`，门禁 `DONE 8/8`），8c 两次真实消息都没派单（主脑续答旧任务，无 `claude -p`），已回滚。子进程仍继承操作员模型环境。见 `docs/m2-i3-verification.md` |
| `/pivot2/` 前端 | **已是 m2-ui 新界面**（2026-12-05，M2-I1 上线）：本机 nginx `39-pivot2-frontend.inc` 的 `alias` 直指主树 `frontend/dist`，该目录已换成合并 `402c27f` 后构建的产物；真实入口 `https://franklynxu-any82.devcloud.woa.com/pivot2/` 实测 37/37（1440×900 与 390×844 × 浅/深），零溢出、零 `console.error`、零非 2xx；`GET /pivot2/api/v1/user/workbench` = 200 / `state: ready` |
| dist 回滚 | 旧包快照 `.artifacts/m2i1/dist-before.tgz`；`mv frontend/dist frontend/dist.bad && tar -xzf .artifacts/m2i1/dist-before.tgz -C frontend`（nginx 直接 alias 目录，**不需要 reload**）；合并提交回滚 `git revert -m 1 402c27f`（之后需重新 `npm run build` 并替换 dist）。详见 `docs/m2-i1-verification.md` |
| 进度台账 | `docs/BOARD.md`（已取代并删除 `docs/progress.md`） |

## 稳定契约

- `pivot_ledger/api.py` (`Ledger`) 是唯一写口，内部统一 `redact()` 与 8 步事件守卫。
- 插件目录 `plugins/{research,code-change,ide-review-sync,external-publish}/plugin.yaml` + `skills/`，零服务端 Python。
- 前端仅总控台 (`console`) 一屏，`src/styles/tokens.css` 独占全部色值。
- 并行协作：一卡一 worktree 一分支，`scripts/wt.sh new|ls|rm <卡号>`；泳道与集成者专属文件见 `Agent.md` §6。
- 本机常驻栈：`scripts/local-stack.sh up|down|status`（8441 + 真 Worker，均从主树；`down` 只停 pid 文件记录的进程组）。
- 库恢复：`.artifacts/m1e/pivot2_dev-before.dump`（M1-E 重启前）+ `pg_restore --clean --if-exists`（见 `docs/m1-loop-runbook.md` §3.2）；M2-I2 重启前备份 `.artifacts/m2i2/pivot2_dev-before.dump`。
- 在途 worktree（2026-12-05，M2-I3 收尾后）：`pivot2-wt/w2`（`wip/w2`，W-2 已回滚，分支保留）；`pivot2-wt/k1`（`wip/k1`，本卡未碰）。`wip/w0` 与 `wip/m2-2` 已合入主树，worktree 与分支已删。

## 验证命令

```bash
cd /data/workspace/TencentProject/pivot2 && bash scripts/done.sh
```

## 已知风险

- **H4 进程物理隔离未通过**：`pivot_worker` 无 namespace / 降权 / chroot，子进程与宿主同 uid，绝对路径可读其他 Job 的工作区与附件目录。当前只有权限位、CLI 拦截（`gh`/`glab` 守卫）和 git `pushurl` 封锁三道防线。
- **操作员凭据仍被继承**：`strip_control_plane_secrets` 只剥离 `PIVOT_*` / `MAGPIE_*` / `POSTGRES_*` / `PG*` / `DATABASE_URL`；子进程仍继承 `ANTHROPIC_*`（含 `ANTHROPIC_AUTH_TOKEN`）与 `CLAUDE_CODE_*`。是否一并剥离属范围决策，本轮未改。
- **产物未绑 `fencing_token`**：`artifact_registered` 只绑定 `(job_id, sha256, kind)`；同一 Job 重试后，旧租约上传的产物仍可被新回执引用。
- **结论判定是规则不是模型**：空结论与占位结论（已完成 / done / 无 等）由词表拦截，词表外的敷衍结论挡不住。
- **真 Worker 仅限本机 readonly**；未部署，未切流。
- **M1-A / M1-B 遗留（L1–L8）**：
  - L1 插件收窄只能靠 Worker 侧；主脑仍能看到 4 个插件并可能派非 readonly，Worker 拒收后任务停在 `queued`。
    **按在线 Worker 能力过滤可见插件、以及「拒收改为不领取」，均推迟到 M3-0**（方案见 `docs/m1-route-verification.md` §8、`docs/m1-worker-verification.md` §6）。
  - L2 Worker 子进程仍继承 `ANTHROPIC_*` / `CLAUDE_CODE_*`（含 `ANTHROPIC_AUTH_TOKEN`）；H4 进程物理隔离仍未做。
  - L3 **结论已定**：`workbuddy/*` 模型名在 CLI 侧只往 stderr 打一行 `[claude-code:unrecognized_model]`，不影响执行；
    根治在网关侧（Magpie 为这些 ID 提供 served catalog / `modelOverrides`）或换用 CLI 认识的模型 ID；
    副作用是未知模型的请求体 `max_tokens` 被压到 32000（当前 `workbuddy/kimi-k3.1-pro` 网关上限也是 32000，无实际损失）。
    不在 `pivot_worker` 内消除（唯一手段会改变模型能力声明与提示词档案）。
  - L4 **已修**（M1-C，merge `3799eaf`）：`agent/rules/routing.md` 补一句话派单规则；M1-E 三条自然口语实测派单成功。
  - L5 产物标题取自主脑改写后的 `goal`，不是用户原话。
  - L6 **已修**（M1-D，merge `9884514`）：防孤儿四层（PDEATHSIG / 守护哨 / 启动时 `reap_orphans` / 记录清理）。
  - L7 **废弃**：`.artifacts/m1/p8/rollback-8441.sh` 未实跑且会丢弃 2026-12-04 21:20 之后的全部库数据；
    改用 M1-E 的 dump 恢复（命令说明见 `docs/m1-loop-runbook.md` §3.2）。
  - L8 **新增**：主脑仍收附件正文全文，所以它可能自己先算一遍；M1-C 已让「分析 / 比较附件」默认派单，但正文仍进主脑上下文。
- **M1-F 收口（2026-12-05，merge `960814c`，已实现 + 已测试 + 本机 8441/Worker 接线生效，未 push、未部署）**：
  ① 主脑提示词带 `当前时间：YYYY-MM-DD 星期X HH:MM（Asia/Shanghai）`（`pivot_app/prompt.py` + `runner.py` 传入，测试可注入）；
  ② 8441 Worker 心跳 5 秒（只改 `.artifacts/m1/worker-8441/pivot2.toml`，代码默认仍 30）；
  ③ SIGTERM/SIGINT 处理器同步杀进程组并删记录后再退出；
  ④ 工具调用进度改人话（`读取 t6-long.md` / `搜索 "关键词"` / `运行命令`，无 JSON、≤60 字）。
  复测 R1 答对 2026-12-05 星期六未建任务、R2 取消后 3 秒 `claude -p` 归零、R3 `done` 且进度为人话；见 `docs/m1-fix-verification.md`。
- **M1-F 新增遗留**：
  - F1 主脑可能对已取消 / 已结束的历史任务选 `continue_task`，被 `pivot_app/turns.py` 守卫拒掉后整回合 `failed` 且不派单（R2 首次尝试）。
    守卫不在 M1-F 白名单且 M2-0 正在改该文件，未动；建议投影标注不可续作状态或在 runner 侧降级为新建任务。
  - F2 主脑回合 `usage` 为空（`turn_recorded` 的 `detail.usage = {}`），主脑一侧 tokens / cost 无法统计。
  - `pg_ctl` / `pg_restore` 拒绝以 root 运行，postgres 属主是 `pgserver`（uid 1000），需 `setpriv --reuid=1000 --regid=1000 --clear-groups`。
- **前端 shape 曾被并行测试阻断**：合并树上 `tests/test_model_settings.py` 与 `tests/test_integrated_install.py` 的 `monkeypatch` 曾阻断全量 shape（历史记录，当前门禁已绿）。

## 待授权项

- 是否把 `ANTHROPIC_*` / `CLAUDE_CODE_*` 纳入子进程剥离白名单。
- 真实模型额度回放、真实路由准确率评测。
- 启动真 Worker（当前仅限本机 readonly）。
- 连旧库只读迁移、端口 8421 切流。
- 任何生产部署、共享 Nginx 改动。
- 合并 `feat/console-visual-restoration` 到 `main`、以及各 `wip/<卡号>` 分支的合并（串行、逐次授权）。
