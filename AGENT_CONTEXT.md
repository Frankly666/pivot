# Pivot2 · 当前事实快照（AGENT_CONTEXT）

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-04 |
| 仓库 | `/data/workspace/TencentProject/pivot2`（独立 git 仓库，未 push） |
| 分支 | `feat/console-visual-restoration` |
| HEAD | `dd0a08c` feat(kernel): harden ledger, control plane and worker (H1–H4)；本次治理提交见 `docs/BOARD.md` 末行 |
| 形态 | `pivot_ai` + `pivot_loop` + `pivot_ledger` (9 表) + `pivot_tools` + `pivot_app` + `pivot_worker` + `frontend` (总控台) |
| 开发端口 | `127.0.0.1:8441`（连接独立库 `pivot2_dev`，未触碰旧系统 `8421` / nginx / 67 / Mac / 企微） |
| 门禁 | `bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0`（`.artifacts/m0/done-hardening.log`） |
| 里程碑 | M0 收口立规矩（本次）；下一站 M1 第一次真闭环，见 `docs/ROADMAP.md` |
| 进度台账 | `docs/BOARD.md`（已取代并删除 `docs/progress.md`） |

## 稳定契约

- `pivot_ledger/api.py` (`Ledger`) 是唯一写口，内部统一 `redact()` 与 8 步事件守卫。
- 插件目录 `plugins/{research,code-change,ide-review-sync,external-publish}/plugin.yaml` + `skills/`，零服务端 Python。
- 前端仅总控台 (`console`) 一屏，`src/styles/tokens.css` 独占全部色值。
- 并行协作：一卡一 worktree 一分支，`scripts/wt.sh new|ls|rm <卡号>`；泳道与集成者专属文件见 `Agent.md` §6。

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
- **门禁会改写被跟踪的构建缓存**：`frontend/tsconfig.app.tsbuildinfo`、`frontend/tsconfig.node.tsbuildinfo` 在跑完 `done.sh` 后会变脏（内容为相对路径哈希），`scripts/wt.sh rm` 会因此拒绝删除该树，需先 `git checkout --` 这两个文件。
- **路由加固有 2 处待接入 `runner.py`**：`:30` 旧文案指向不存在的「设置 → 模型与用量」；`Answer.dispatches` 插件校验。见 `docs/router-eval-verification.md`。
- **前端 shape 曾被并行测试阻断**：合并树上 `tests/test_model_settings.py` 与 `tests/test_integrated_install.py` 的 `monkeypatch` 曾阻断全量 shape（历史记录，当前门禁已绿）。

## 待授权项

- 是否把 `ANTHROPIC_*` / `CLAUDE_CODE_*` 纳入子进程剥离白名单。
- 真实模型额度回放、真实路由准确率评测。
- 启动真 Worker（当前仅限本机 readonly）。
- 连旧库只读迁移、端口 8421 切流。
- 任何生产部署、共享 Nginx 改动。
- 合并 `feat/console-visual-restoration` 到 `main`、以及各 `wip/<卡号>` 分支的合并（串行、逐次授权）。
