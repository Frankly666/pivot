# Pivot2 施工进度台账（对应 04 §5）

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
