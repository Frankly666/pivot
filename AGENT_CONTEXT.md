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
当前状态：`DONE 8/8`（unit / shape / budget / accept 10/10 on 隔离随机端口 / layer / touch T1-T6 / frontend / writes 全绿）。
Agent Composer：2026-12-04 已按 `anomalyco/opencode@8c49c370…` 官方 `editor.tsx/css` 修正视觉：12px 圆角输入舱、44px 工具栏、13px/20px 文字区、横排附件卡、模型下拉与方形发送按钮，保留总控台；真实 Chromium 三尺寸双主题与交互通过。共享输入、私有附件、幂等收件、按 turn 停止与数据库恢复已实现，详见 `docs/composer-verification.md`；ADR-0002 保持 Proposed。真实模型/Worker 未调用，未部署/切流。当前合并树全量 shape 被并行 `tests/test_model_settings.py` 与 `tests/test_integrated_install.py` 的 `monkeypatch` G6b 阻断；Composer 自身无死样式/网络越界。
现网接通更新：2026-12-04 正常入口 `https://franklynxu-any82.devcloud.woa.com/pivot2/` 已 200，8441 使用同源 `/magpie/`，真实 Chromium 官方 iframe 无 blocked/pageerror，最终 `DONE 8/8`。新增共享 Nginx 独立 39-pivot2 include，18-magpie 仅增同源 frame CSP；旧 /pivot/ 未动，旧 .test 入口已停，生产 Magpie PID 9233 未重启。首次在该域名仍需官方表单登录，不代登或绕过；证据 `.artifacts/integrated/live-connection-verdict.json`、`done-live-connection.log`。
待用户许可项（T6 切流）：真实模型额度回放、连旧库只读迁移、端口 8421 切流、启动真 Worker。
