# XB · 交互全覆盖基线验收（A 阶段）

| 项 | 实测 |
| --- | --- |
| 日期 | 2026-12-06 |
| 基线 | `3c10c5a` 主树源码（M2-2），现网 `dist` = U1 产物（`index-C-rWcPbp.js` 系列之前的 U1 分支产物） |
| 预演 | `git merge-tree --write-tree HEAD wip/u1` → `ba100476da0e37333972e62b8b60fcb34e863e72`，clean（无冲突输出） |
| 合并 | `git merge --no-ff wip/u1` → `6c131ca82f59015cf4fe4534bf9fee49f339585f`；主线 `feat/console-visual-restoration` |
| 临时树 | `pivot2-wt/xb-tmp`（detached HEAD `6c131ca`）：`bash scripts/done.sh` → `DONE 8/8`（`.artifacts/xb-done.log`），`shape violations: 0`（`scripts/check_shape.py`） |
| 指纹比对 | 临时树 `npm run build` 产物与主树 `frontend/dist` 逐文件同名同哈希：`index-DPj_aEji.js`、`index-Cl9_zcZL.css` 及 8 个分包（`.artifacts/xb-build.log`）；真实入口 `https://franklynxu-any82.devcloud.woa.com/pivot2/` 返回的正是该指纹 |
| 未换 dist | A 阶段只做比对，未替换 `frontend/dist`；本文件记录的是 U1 已换后的现网事实 |
| 冻结 | `wip/m2-3` 与 U1 分叉 10 文件，冻结不合并；`wip/u1` 已合并 |
| 事实快照 | `AGENT_CONTEXT.md` 的日期/HEAD/门禁/现网 dist 段已刷新 |
| 服务 | `8441` PID `1657210`，Worker PID `1657463`，均未重启；nginx 未改、未 push、未合 main |

## 分叉事实

- `m2-3` 与 U1 在 10 个前端文件上分叉（`git diff --stat HEAD wip/m2-3`），主树以 U1 官方契约为准。
- 主树相对 `3c10c5a` 已包含 `wip/u1` 的 15 文件 U1 官方组件，另有 U1 三轮迭代与合并提交。

## 回滚

- 源码：`git revert -m 1 6c131ca`（会回到 `3c10c5a` 一侧；`docs/BOARD.md` 与本文档需同步）。
- dist：`.artifacts/m2i3/dist-before.tgz` / `frontend/dist.u1-before/` 为更早快照；U1 前包见 `.artifacts/pivot2-goal/dist-u1-before.tgz`（pivot 参考仓）。
