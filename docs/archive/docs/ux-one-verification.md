# UX-ONE · 交互全覆盖验收（2026-12-06）

| 项 | 实测 |
| --- | --- |
| 基线 | XB：`6c131ca` 合并 U1 官方契约源码；`wip/m2-3` 冻结 |
| 三波 | C1（`b10278e`）/ C2（`ee5d7cc`）/ C3（`6801ec0`），各树 `DONE 8/8`、shape 0、48/48 前端测试与 `test_m22_frontend.py` 不红不改断言 |
| 夹具 | `pivot2-lab/ux-states/`：`STATES.md` 152 条、`INTERACTIONS.md` 61 个具体动作名、`matrix.json` 304 条、`copymap.md`、`harness.py`、`finish.py`、`heartbeat.json`（5 分钟） |
| 六关 | G0 出处 / G1 门禁 / G2 逐帧 / G3 录像 / G4 对照 / G5 干净 **全 pass**（`.artifacts/ux-one/verdict.json`） |
| 矩阵 | 304 条 × 正常/等待/失败/禁用/离线 × 1440×900,390×844 × 浅深；**304/304**、零 FAIL；每条 ≥12 帧@50ms、`record_video_dir` 录像、末3帧收敛、reduced-motion、对比度≥4.5、触控区、逐字文案、写请求0、真模型0 |
| 操作录像 | 4 段 `video/operation-*.webm` + 4 段状态录像全组；`OPERATIONS.md` 68 步、零 FAIL；`operation-shots/` 68 张 |
| J1–J6 | `jury/verdict.json` 全 pass；`compare/` 6 张并排对照图 |
| 上线 | `dist-before.tgz` 备份；临时树 build 原子换 `frontend/dist`：前 `index-DPj_aEji.js` → 后 `index--BeFnLfG.js`；真实入口 37/37、零溢出、零 `console.error`、零非 2xx、PID `1657210`/`1657463` 不变 |
| 护栏 | `/tmp/pw_venv/bin/python` + chromium-1148 + PIL；录像只走 Playwright；ux-one 195M ≤100G、并行 Chromium ≤2、每轮 df/free 检查；对比工具只在 `pivot2-lab/ux-tools/` |

## 逐条照抄说明

逐条「照抄 / 因官方几何未照抄 / 出处」见 `FINAL.md` 与 `pivot2-lab/ux-states/copymap.md`。

## 回滚

```bash
cd /data/workspace/TencentProject/pivot2
tar xzf .artifacts/ux-one/dist-before.tgz   # 恢复 frontend/dist
```
源码回滚按 `git log` 的 `feat(ux-one)` 结案提交与三波 merge 逆向处理。
