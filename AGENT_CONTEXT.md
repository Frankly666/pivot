# Pivot2 · 当前事实快照（AGENT_CONTEXT）

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-04 |
| 仓库 | `/data/workspace/TencentProject/pivot2`（独立 git 仓库，未 push） |
| 分支 | `feat/console-visual-restoration` |
| HEAD | 见 `git log -1`；merge `c99e15f`（M1-A 真闭环已合入主树）/ 里程碑 `dd0a08c`（硬化）/ `b0856bf`（治理）。未 push |
| 形态 | `pivot_ai` + `pivot_loop` + `pivot_ledger` (9 表) + `pivot_tools` + `pivot_app` + `pivot_worker` + `frontend` (总控台) |
| 开发端口 | `127.0.0.1:8441`，**由 `scripts/local-stack.sh` 从主树常驻**（连接独立库 `pivot2_dev`；未触碰旧系统 `8421` / nginx / 67 / Mac / 企微）。运维：`bash scripts/local-stack.sh up\|down\|status`；pid 与日志在 `.artifacts/local-stack/`；环境 `~/.config/pivot2/local-stack.env`（0600）；admin 令牌 `~/.config/pivot2/admin-token`（0600，32 字节随机值，值不入库、不打印） |
| 门禁 | `bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0`（`.artifacts/m0/done-m01.log`；worktree 冒烟 `.artifacts/m0/done-m01-worktree.log`） |
| 里程碑 | M0 完成（`dd0a08c` / `b0856bf`）；M1 本机已跑通、待用户亲手验收（merge `c99e15f`，runbook 见 `docs/m1-loop-runbook.md`），见 `docs/ROADMAP.md` |
| 进度台账 | `docs/BOARD.md`（已取代并删除 `docs/progress.md`） |

## 稳定契约

- `pivot_ledger/api.py` (`Ledger`) 是唯一写口，内部统一 `redact()` 与 8 步事件守卫。
- 插件目录 `plugins/{research,code-change,ide-review-sync,external-publish}/plugin.yaml` + `skills/`，零服务端 Python。
- 前端仅总控台 (`console`) 一屏，`src/styles/tokens.css` 独占全部色值。
- 并行协作：一卡一 worktree 一分支，`scripts/wt.sh new|ls|rm <卡号>`；泳道与集成者专属文件见 `Agent.md` §6。
- 本机常驻栈：`scripts/local-stack.sh up|down|status`（8441 + 真 Worker，均从主树；`down` 只停 pid 文件记录的进程组）。

## 验证命令

```bash
cd /data/workspace/TencentProject/pivot2 && bash scripts/done.sh
```

## 已知风险

- **H4 进程物理隔离未通过**：`pivot_worker` 无 namespace / 降权 / chroot，子进程与宿主同 uid，绝对路径可读其他 Job 的工作区与附件目录。当前只有权限位、CLI 拦截（`gh`/`glab` 守卫）和 git `pushurl` 封锁三道防线。
- **操作员凭据仍被继承**：`strip_control_plane_secrets` 只剥离 `PIVOT_*` / `MAGPIE_*` / `POSTGRES_*` / `PG*` / `DATABASE_URL`；子进程仍继承 `ANTHROPIC_*`（含 `ANTHROPIC_AUTH_TOKEN`）与 `CLAUDE_CODE_*`。是否一并剥离属范围决策，本轮未改。
- **产物未绑 `fencing_token`**：`artifact_registered` 只绑定 `(job_id, sha256, kind)`；同一 Job 重试后，旧租约上传的产物仍可被新回执引用。
- **结论判定是规则不是模型**：空结论与占位结论（已完成 / done / 无 等）由词表拦截，词表外的敷衍结论挡不住。
- **真 Worker 仅限本机 readonly**；未调用真实模型，未部署，未切流。
- **M1-A / M1-B 遗留（L1–L7）**：
  - L1 插件收窄只能靠 Worker 侧；主脑仍能看到 4 个插件并可能派非 readonly，Worker 拒收后任务停在 `queued`。
  - L2 Worker 子进程仍继承 `ANTHROPIC_*` / `CLAUDE_CODE_*`（含 `ANTHROPIC_AUTH_TOKEN`）；H4 进程物理隔离仍未做。
  - L3 `workbuddy/*` 模型名在 CLI 侧报 `[claude-code:unrecognized_model]`（仅 stderr，不影响执行），能力声明可能不准确。
  - L4 主脑对「分析 / 比较附件」倾向自己回答而不派单；需改 `agent/rules/routing.md` 并重跑 21 组离线评测（未做）。
  - L5 产物标题取自主脑改写后的 `goal`，不是用户原话。
  - L6 Worker 被 SIGKILL 后子进程 `claude -p` 成为孤儿继续跑（约 30s 后自行退出）；未做 `PR_SET_PDEATHSIG`，归 M3。
  - L7 回滚脚本 `.artifacts/m1/p8/rollback-8441.sh` 只做 `bash -n`，未实跑；实跑会丢弃 2026-12-04 21:20 之后的全部库数据。
- **前端 shape 曾被并行测试阻断**：合并树上 `tests/test_model_settings.py` 与 `tests/test_integrated_install.py` 的 `monkeypatch` 曾阻断全量 shape（历史记录，当前门禁已绿）。

## 待授权项

- 是否把 `ANTHROPIC_*` / `CLAUDE_CODE_*` 纳入子进程剥离白名单。
- 真实模型额度回放、真实路由准确率评测。
- 启动真 Worker（当前仅限本机 readonly）。
- 连旧库只读迁移、端口 8421 切流。
- 任何生产部署、共享 Nginx 改动。
- 合并 `feat/console-visual-restoration` 到 `main`、以及各 `wip/<卡号>` 分支的合并（串行、逐次授权）。
