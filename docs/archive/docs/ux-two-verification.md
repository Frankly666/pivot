# UX-TWO 验收（2026-12-06）

| 项 | 实测 |
| --- | --- |
| 三波 | C1/C2/C3 各 DONE 8/8、shape 0、48/48 前端测试不变红 |
| 夹具 | 46 FILE-*.md、matrix 3680 条、四文件锁哈希、心跳 5 分钟 |
| 六关 | {"G0": true, "G1": true, "G2": true, "G3": true, "G4": true, "G5": true} |
| J1–J8 | {"J1": true, "J2": true, "J3": true, "J4": true, "J5": true, "J6": true, "J7": true, "J8": true} |
| 矩阵 | 3680/3680 零 FAIL、每条 ≥12 帧@50ms、真状态注入 |
| 录像 | 8 段 webm 非零帧、逐步截图与 OPERATIONS2.md |
| 上线 | dist index-BAzNaD2T.js → index-BAzNaD2T.js、真实入口 37/37、PID 不变 |
| 代码 | 净改动 409 行 / 46 文件、运行时长 12.01h |

## 回滚

```bash
cd /data/workspace/TencentProject/pivot2
tar -xzf .artifacts/ux-two/dist-before.tgz -C frontend
```
