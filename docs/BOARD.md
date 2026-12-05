# Pivot2 · 看板（取代 docs/progress.md）

本文件是唯一进度台账。历史行自 `docs/progress.md` 原样迁入（该文件已删除），并补齐 `08aa66f` 与本次硬化提交。
在途卡与里程碑定义见 `docs/ROADMAP.md`，并行规则见 `Agent.md` §6。

## 历史台账

| 阶段 | 开始 | 完成 | commit | DoD 证据 |
| --- | --- | --- | --- | --- |
| T0 骨架+门禁+done.sh | 2026-12-03 | 2026-12-03 | 7555dc7 | `check_shape.py` 0 violations；`done.sh` 输出 `DONE 1/8` |
| T1 pivot_ai+pivot_loop | 2026-12-03 | 2026-12-03 | 6adbd8a | `done.sh` 输出 `DONE 3/8`（`PASS unit/shape/layer`）；`pivot_ai`=110 / `pivot_loop`=158 |
| T2 pivot_ledger+投影 | 2026-12-03 | 2026-12-03 | 10eb5f1 | `done.sh` 输出 `DONE 4/8`（`PASS writes`）；`pivot_ledger`=1261；9 tables |
| T3 Router+用户/Worker/Admin API+插件宿主 | 2026-12-03 | 2026-12-03 | 1b44470 | `done.sh` `DONE 4/8`；`pivot_tools`=45 / `pivot_app`=1045 |
| T4 pivot_worker+执行器SPI+试金石T1-T5 | 2026-12-03 | 2026-12-03 | 9f044ba | `pivot_worker`=591（core_total=3210≤8000）；`test_worker` + `T1-T5` 绿 |
| Agent Composer 与持久回合（未部署） | 2026-12-03 | 2026-12-03 | 未提交 | ADR-0002 Proposed；隔离 `DONE 8/8`，真实 Chromium 三尺寸双主题与真实 FastAPI/PG+模拟主脑闭环通过；含附件、目标、幂等、两 Runner、恢复、精确停止和会话隔离。真实模型/Worker 待许可实测；见 `docs/composer-verification.md` |
| 顶部 Magpie 工作台与一体安装（同源隔离接入） | 2026-12-03 | 2026-12-04 | 未提交 | `./install.sh` 固定官方版本/SHA-256；空 HOME 安装、真实 PID 重启恢复、重复安装保持、官方弹窗登录/完整导航/假供应商、刷新选模到下一回合、手机/草稿/附件/任务引用/故障隔离通过；合并 `DONE 8/8`。生产 Magpie 仅只读复用发现，共享 Nginx 未改；现网 HTTPS、真实 OAuth/同步/额度、会话撤销、真实用户 systemd/机器重启未实测或 BLOCKED；见 `deploy/INSTALL.md`、`docs/model-settings-verification.md`、`.artifacts/integrated/`；2026-12-04 现网 `/pivot2/` 已接通本机官方 `/magpie/`（自动官方会话、弹窗自动读取 167 个模型、主题跟随），合并 `DONE 8/8`（`done-picker-autoload.log`） |
| 主脑路由加固与离线评测集（V 阶段前置） | 2026-12-04 | 2026-12-04 | 见本次提交 | 隔离 `DONE 8/8` + `shape violations: 0`（`.artifacts/router-eval/done.log`）；`tests/test_router_eval.py` 21/21 通过；系统提示词 1272→2956 字符、core_total 4211→4245、tests_total 1797→1986；5 种 Decision 未变。**未调用真实模型、未跑真 Worker**；真实路由准确率待 V 阶段回放。2 处待接入 `runner.py`（`:30` 旧文案指向不存在的「设置 → 模型与用量」、`Answer.dispatches` 插件校验）；见 `docs/router-eval-verification.md` |
| 一体安装器修复与工作台会话加固 | 2026-12-04 | 2026-12-04 | 08aa66f | 删除必崩 F821 语句；gateway token 复用分支不再读写已有 Magpie 的供应商/账号/Web Key；admin token 改为随机值并以 0600 落盘；凭据文件校验（普通文件、非符号链接、0600）。未改共享 Nginx、未重启现网 8441/Magpie；模板中的前置网关鉴权仅为注释，未在真实 Nginx 启用；见 `docs/installer-security-verification.md` |
| 内核 + 控制面 + Worker 硬化（H1–H4） | 2026-12-04 | 2026-12-04 | dd0a08c | 隔离 `DONE 8/8` + `shape violations: 0`（`.artifacts/m0/done-hardening.log`）；H1 崩溃恢复只派单/回复一次、H2 只有「合法终结回执 + exit 0」才结案且拒绝空/占位结论与伪造产物、H3 30s/120s 退避与 3 次上限、H4 剥离控制面凭据 + CLI 守卫 + 账本最小权限角色。**H4 进程物理隔离未通过**；子进程仍继承 `ANTHROPIC_*`/`CLAUDE_CODE_*`；产物未绑 `fencing_token`；结论判定是规则不是模型；真 Worker 仅限本机 readonly；未调用真实模型、未部署；见 `docs/adr-0003-kernel-hardening.md`、`docs/kernel-hardening-verification.md`、`docs/worker-hardening-verification.md` |
| M0 收口立规矩（路线图/看板/并行规则/worktree 助手） | 2026-12-04 | 2026-12-04 | b0856bf | `docs/ROADMAP.md`、`docs/BOARD.md`、`Agent.md` §6、`scripts/wt.sh`；worktree 冒烟 `DONE 8/8`（`.artifacts/m0/done-worktree.log`），主树终验 `DONE 8/8`（`.artifacts/m0/done-final.log`） |
| M0.1 集成者收尾（停止跟踪 tsbuildinfo + 刷新快照） | 2026-12-04 | 2026-12-04 | 见本次提交 | `git rm --cached frontend/tsconfig.{app,node}.tsbuildinfo` + `.gitignore` 追加 `*.tsbuildinfo`；`AGENT_CONTEXT.md` 删已修小债与已根治风险；主树 `DONE 8/8` + `shape violations: 0`（`.artifacts/m0/done-m01.log`），worktree 冒烟 `DONE 8/8`（`.artifacts/m0/done-m01-worktree.log`），`scripts/wt.sh rm` 一次成功 |
| M1-A 本机第一次真闭环（`wip/m1-loop`） | 2026-12-04 | 2026-12-04 | `d8aaeae`（已由 `c99e15f` 合入主树） | 隔离栈 + 真模型 + 真 Worker readonly 跑通 3 个任务 + 1 次返工 + 2 次故障演练 + 界面证据 + P8 切 8441 冒烟；`DONE 8/8`（`.artifacts/m1/done-p7.log`）；见 `docs/m1-loop-verification.md`、`docs/m1-loop-runbook.md` |
| M1-B 合并 m1-loop 并转为主树常驻（集成者卡） | 2026-12-04 | 2026-12-04 | merge `c99e15f` + 本次收尾提交 | `git merge --no-ff wip/m1-loop`；临时干净树 `DONE 8/8` + `shape violations: 0`（`.artifacts/m1b/done-merge.log`）；证据搬到主树 `.artifacts/m1/`；新增 `scripts/local-stack.sh`；8441 与真 Worker 由主树常驻并冒烟通过（`/api/health` 200、公网 `/pivot2/api/health` 200、admin 401/401/200、只读任务 `tsk_56cc81657b0f40` 证据结案）；隔离栈已停、4 个陈旧 pytest postgres 已结束、worktree 与分支 `wip/m1-loop` 已删；未 push；见 `docs/m1-loop-verification.md` §M1-B |
| M1-C 一句话派单（`wip/m1-route`） | 2026-12-04 | 2026-12-04 | `304d6b8`（已由 `3799eaf` 合入主树） | 改 `agent/rules/routing.md` + `pivot_app/runner.py` + `pivot_app/prompt.py` + `plugins/research/plugin.yaml`；新增 `tests/test_m1route_dispatch.py`；树内 `DONE 8/8`。遗留 L4 已修；「按在线 Worker 能力过滤可见插件」只写方案不做，推迟到 M3-0；见 `docs/m1-route-verification.md` |
| M1-D Worker 稳定性（`wip/m1-worker`） | 2026-12-04 | 2026-12-04 | `03c73b4`（已由 `9884514` 合入主树） | 新增 `pivot_worker/procguard.py`（防孤儿四层）、改 `host.py` / `cli.py`；新增 `tests/test_m1worker_stability.py`；树内 `DONE 8/8`。遗留 L6 已修；L3 结论已定（根治在网关侧；未知模型 `max_tokens` 被压到 32000）；「拒收改为不领取」推迟到 M3-0；见 `docs/m1-worker-verification.md` |
| M1-E 合并 M1-C / M1-D 并上线（集成者卡） | 2026-12-04 | 2026-12-05 | merge `3799eaf` + merge `9884514` + 本次收尾提交 | 两次 `git merge --no-ff` 无冲突；临时干净树门禁 `DONE 8/8` + `shape violations: 0`（`.artifacts/m1e/done-route.log`、`.artifacts/m1e/done-worker.log`）；`pg_dump` 备份 `pivot2_dev` → `.artifacts/m1e/pivot2_dev-before.dump`；`local-stack.sh down → up → status` 成功，8441 与真 Worker 从主树运行、Worker `last_seen_at` 持续更新；三条自然口语冒烟全部通过（a `tsk_ece59d819bae43` 约 53s research+report、b `tsk_b5c2407e55f54f` 约 10s 答出周铭、c 直接回答星期三未建任务），无残留 `claude -p`；M1-D 证据搬到 `.artifacts/m1d/`；两棵 worktree 与分支 `wip/m1-route` / `wip/m1-worker` 已删；停 2 个残留 postgres（`/data/tmp/tmptjqwnj1g/pg`、`/data/tmp/tmpogx4xxlg/pg`）；未 push；见 `docs/m1-integration-verification.md` |
| M1-F M1 收口小修并上线（集成者卡） | 2026-12-05 | 2026-12-05 | merge `960814c`（`wip/m1-fix` `fb993ff`）+ 本次收尾提交 | 四项小修：① 主脑提示词带当前时间（Asia/Shanghai，runner 传入、测试可注入）② 8441 Worker 心跳 5 秒（只改 TOML）③ 信号处理器同步杀进程组并删记录后再退出，竞态用例 20/20 ④ 工具调用进度改人话（无 JSON、≤60 字）；树内与合并后临时树门禁均 `DONE 8/8` + `shape violations: 0`；`pg_dump` 备份 → `local-stack.sh down → up`；R1 答对 2026-12-05 星期六未建任务、R2 取消后 3 秒 `claude -p` 归零、R3 `done` 且进度事件为人话；未 push；见 `docs/m1-fix-verification.md` |

| M2-I1 合并 m2-ui 并上线 `/pivot2/`（集成者卡） | 2026-12-05 | 2026-12-05 | merge `402c27f` + 本次收尾提交 | `git merge --no-ff wip/m2-ui` 无冲突；临时干净树门禁 `DONE 8/8` + `shape violations: 0`（`.artifacts/m2i1/done-merge.log`）；临时树 `npm run build` 后原子切换主树 `frontend/dist`（旧包备份 `.artifacts/m2i1/dist-before.tgz`）；经本机 nginx 真实入口 `https://franklynxu-any82.devcloud.woa.com/pivot2/` 实测 37/37（1440×900 与 390×844 × 浅/深 × 任务墙/已完成卡详情/展开对话/设置），零横向溢出、零 `console.error`、零非 2xx；`GET /pivot2/api/v1/user/workbench` = **200 / `state: ready`**（与 vite 预览下的 403/unconfigured 不同）；8441 与 Worker PID 前后不变；临时树与 `dist.prev` 已删、`wip/m2-ui` worktree 与分支已删；未重启 8441/Worker、未改 nginx、未 push；见 `docs/m2-i1-verification.md` |

| M2-I2 合并 M2-0 并重启 8441（集成者卡） | 2026-12-05 | 2026-12-05 | merge `73cf535` + `15a7205` + 本次收尾提交 | `git merge --no-ff wip/m2-0` 无冲突；`scripts/shape_budget.json` 仅 `pivot_app` 2000 → 2500（`core_total` 8000 不变）；临时干净树门禁 `DONE 8/8` + `shape violations: 0`（`.artifacts/m2i2/done-merge.log`，`pivot_app` 2017 行）；`pg_dump` 备份 → `local-stack.sh down → up → status`（8441 `3298030`→`3515504`，Worker `3298109`→`3515717`）；真实入口 `https://franklynxu-any82.devcloud.woa.com/pivot2/` 实测 **37/37**，零溢出、零 `console.error`、**零非 2xx**（类型化响应未让历史数据报 500）；`GET /user/snapshot` 50/50 任务带 `actions`，30 个 done research 任务带「据此再深挖」；done 任务调 `cancel` 动作 → **409**「按钮已过期，请刷新」且任务不变；真实执行 1 次 `followup:0` → 子任务 `tsk_db381ac8e2bb45` 的 `after_task_id` 指向原任务、真 Worker 领单带证据结案、`completed` 只 1 次、无残留 `claude -p`；Worker `last_seen_at` 5 秒心跳持续刷新；ADR-0004 状态改为 Accepted；`pivot2-wt/m2-0` 门禁日志已搬到 `.artifacts/m2-0/` 且 worktree 与分支 `wip/m2-0` 已删；未改 nginx、未在主树 build、未 push；见 `docs/m2-i2-verification.md` |
| M2-I3 合并 M2-2 + ADR-0005，W-2 回滚（集成者卡） | 2026-12-05 | 2026-12-05 | merge `e9da6a3` + merge `7ea5f2e` + `1374103` + `a4efdbd`；W-2 合并 `3a75719` 已回滚 | 前端证据视图已上 `/pivot2/`：真实入口 37/37，M2-2 真实数据场景 148/148，零溢出、零 console.error、零非 2xx（已删报告的 1 条 404 单列）。ADR-0005 状态改为 Accepted，5 条裁决已写入。`pivot_worker` 预算 2200→2600。W-2 已合入并门禁 `DONE 8/8`，但 8c 两次真实消息都没有派单（主脑续答旧任务 `tsk_8d1bb6b7ce9f4c`，无 `claude -p`），已按失败处理回滚：TOML 还原、`git revert -m 1` 撤掉合并、栈重新拉起。常驻 Worker **不是** v2 守护。未改 nginx、未 push。见 `docs/m2-i3-verification.md` |

| XB 基线（交互全覆盖 A 阶段） | 2026-12-06 | 2026-12-06 | merge `6c131ca`（`--no-ff wip/u1`）+ 本次收尾提交 | `merge-tree` 预演 clean；临时树 `DONE 8/8`、shape 0、build 指纹与现网 `dist` 逐文件一致（未换 dist）；`8441`/Worker PID 不变；**`wip/m2-3` 冻结**（与 U1 分叉 10 文件）；`AGENT_CONTEXT.md` 已刷新；见 `docs/xb-verification.md`。后续 UX-ONE 三波照抄以 U1 源码为唯一基线 |

> 迁入行保持原文。两处旧措辞的对应关系：主脑路由加固行的「见本次提交」= `49fdb0a`；Composer 行与顶部 Magpie 工作台行的「未提交」= 已随 `d09c8a2` 入库。

## 在途卡

在途卡 ≤ 3，且文件白名单互不重叠（`Agent.md` §6）。合并由用户授权、串行进行。

| 卡号 | 里程碑 | 泳道 | 分支 | 文件白名单 | 状态 | 证据 |
| --- | --- | --- | --- | --- | --- | --- |
| M2-0 | M2 | 契约（跨泳道） | `wip/m2-0`（已由 M2-I2 合并 `73cf535`，worktree 与分支已删） | `pivot_app/` `plugins/` `tests/test_m20_*.py` `docs/` | **✅ 已合并上线** | 卡片动作协议 + 类型化契约；门禁 `DONE 8/8`、真实入口 37/37、followup 真跑 1 次；见 `docs/m2-0-verification.md`、`docs/m2-i2-verification.md` |
| m2-ui | M2 | 前端 | `wip/m2-ui`（已由 M2-I1 合并 `402c27f`，worktree 与分支已删） | `frontend/` | **✅ 已合并上线** | 新界面已上 `/pivot2/`；门禁 `DONE 8/8`、真实入口 37/37；见 `docs/m2-ui-verification.md`、`docs/m2-i1-verification.md` |

> M2-I1 已合并 m2-ui（`402c27f`），`pivot2-wt/m2-ui` 与分支 `wip/m2-ui` 已删。
> M2-I2 已合并 M2-0（`73cf535`），`pivot2-wt/m2-0` 与分支 `wip/m2-0` 已删；**`w0`（`wip/w0`）仍在途，本卡未碰其改动**。
> M2-I3 已合并 m2-2（`e9da6a3`）与 w0（`7ea5f2e`）。W-2 合并后 8c 未派单，已回滚；`wip/w2` 仍在。`wip/k1` 本卡未碰。
