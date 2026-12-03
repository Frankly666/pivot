# Pivot2 施工进度台账（对应 04 §5）

| 阶段 | 开始 | 完成 | commit | DoD 证据 |
| --- | --- | --- | --- | --- |
| T0 骨架+门禁+done.sh | 2026-12-03 | 2026-12-03 | 7555dc7 | `check_shape.py` 0 violations；`done.sh` 输出 `DONE 1/8` |
| T1 pivot_ai+pivot_loop | 2026-12-03 | 2026-12-03 | 6adbd8a | `done.sh` 输出 `DONE 3/8`（`PASS unit/shape/layer`）；`pivot_ai`=110 / `pivot_loop`=158 |
| T2 pivot_ledger+投影 | 2026-12-03 | 2026-12-03 | 10eb5f1 | `done.sh` 输出 `DONE 4/8`（`PASS writes`）；`pivot_ledger`=1261；9 tables |
| T3 Router+用户/Worker/Admin API+插件宿主 | 2026-12-03 | 2026-12-03 | 1b44470 | `done.sh` `DONE 4/8`；`pivot_tools`=45 / `pivot_app`=1045 |
| T4 pivot_worker+执行器SPI+试金石T1-T5 | 2026-12-03 | 2026-12-03 | 9f044ba | `pivot_worker`=591（core_total=3210≤8000）；`test_worker` + `T1-T5` 绿 |
| T5 前端总控台(搬/拆/剪) + F1-F6 + T6 | 2026-12-03 | 2026-12-03 | T5 commit | `done.sh` 输出 `DONE 7/8`（只差 `accept` 8441 服务）；`frontend_src`=1692 / `css`=506 (3 files) |
