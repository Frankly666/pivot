# Pivot2 施工进度台账（对应 04 §5）

| 阶段 | 开始 | 完成 | commit | DoD 证据 |
| --- | --- | --- | --- | --- |
| T0 骨架+门禁+done.sh | 2026-12-03 | 2026-12-03 | 7555dc7 | `check_shape.py` 0 violations；`done.sh` 输出 `DONE 1/8` |
| T1 pivot_ai+pivot_loop | 2026-12-03 | 2026-12-03 | 6adbd8a | `done.sh` 输出 `DONE 3/8`（`PASS unit/shape/layer`）；`pivot_ai`=110 / `pivot_loop`=158 |
| T2 pivot_ledger+投影 | 2026-12-03 | 2026-12-03 | T2 commit | `done.sh` 输出 `DONE 4/8`（`PASS writes`）；`pivot_ledger`=1261；9 tables，投影恒定+守卫+脱敏单测全绿 |
