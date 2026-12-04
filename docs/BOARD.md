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

> 迁入行保持原文。两处旧措辞的对应关系：主脑路由加固行的「见本次提交」= `49fdb0a`；Composer 行与顶部 Magpie 工作台行的「未提交」= 已随 `d09c8a2` 入库。

## 在途卡

在途卡 ≤ 3，且文件白名单互不重叠（`Agent.md` §6）。合并由用户授权、串行进行。

| 卡号 | 里程碑 | 泳道 | 分支 | 文件白名单 | 状态 | 证据 |
| --- | --- | --- | --- | --- | --- | --- |
| M1-C | M1 | 待定（等 M1-B 的 merge 提交 `c99e15f`） | 待开（`wip/m1-c`） | 待定 | 已登记，未开树 | 依赖 `c99e15f`；本卡未替它开树 |
| M1-D | M1 | 待定（等 M1-B 的 merge 提交 `c99e15f`） | 待开（`wip/m1-d`） | 待定 | 已登记，未开树 | 依赖 `c99e15f`；本卡未替它开树 |
| m2-ui | M2 | 前端 | 待开（`wip/m2-ui`） | `frontend/` | 已登记，未开树（`pivot2-wt/m2-ui` 当前不存在） | 前端泳道；本卡未碰 `frontend/` |

> M1-B 登记时主树只存在 `wip/m1-route` 与 `wip/m1-worker` 两个 worktree（均在 `c99e15f` 上、无提交、无改动）；
> `m2-ui` 尚未开出。上表泳道/白名单待各卡自己确认。
