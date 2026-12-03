# Pivot2 · 当前事实快照（AGENT_CONTEXT）

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-03 |
| 仓库 | `/data/workspace/TencentProject/pivot2`（`main` 分支，独立 git 仓库） |
| 形态 | `pivot_ai` + `pivot_loop` + `pivot_ledger` (9 表) + `pivot_tools` + `pivot_app` + `pivot_worker` + `frontend` (总控台) |
| 开发端口 | `127.0.0.1:8441`（连接独立库 `pivot2_dev`，未触碰旧系统 `8421` / nginx / 67 / Mac / 企微） |

## 稳定契约
- `pivot_ledger/api.py` (`Ledger`) 是唯一写口，内部统一 `redact()` 与 8 步事件守卫。
- 插件目录 `plugins/{research,code-change,ide-review-sync,external-publish}/plugin.yaml` + `skills/`，零服务端 Python。
- 前端仅总控台 (`console`) 一屏，`src/styles/tokens.css` 独占全部色值。

## 验证命令
```bash
cd /data/workspace/TencentProject/pivot2 && bash scripts/done.sh
```
当前状态：`DONE 8/8`（unit / shape / budget / accept 10/10 on 8441 / layer / touch T1-T6 / frontend / writes 全绿）。
待用户许可项（T6 切流）：真实模型额度回放、连旧库只读迁移、端口 8421 切流、启动真 Worker。
