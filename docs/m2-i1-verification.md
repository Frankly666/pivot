# M2-I1 · 新界面上线（合并 `wip/m2-ui` → 主树，替换 `/pivot2/` 静态包）· 验收

- 仓库 `/data/workspace/TencentProject/pivot2`，分支 `feat/console-visual-restoration`
- 角色：集成者。只合 `wip/m2-ui`（`19aaecc`）；未碰 `wip/m2-0`、`wip/m1-fix`、`wip/w0`
- 开工前置：等到 `feat/console-visual-restoration` 出现 `7e111f1 chore(m1): close M1 after acceptance`（轮询 8 分钟后满足），等待期间零写入

## 提交

| commit | 内容 |
| --- | --- |
| `402c27f` | `merge: m2-ui new console (wip/m2-ui)`（`--no-ff`，父 `7e111f1` + `19aaecc`，38 文件，无冲突） |
| 本次收尾提交 | `chore(m2): ship the new console to /pivot2/`（BOARD / AGENT_CONTEXT / 本文件） |

## 步骤与实测

| 步骤 | 结果 |
| --- | --- |
| 1 记录 PID、主树干净 | `git status --porcelain -uall` 为空；8441 PID `3298030`、Worker PID `3298109` |
| 2 合并 | `git merge --no-ff wip/m2-ui` 一次成功，零冲突（`git merge-tree` 预演亦无冲突）；无 BOARD/AGENT_CONTEXT 冲突，无需手工合 |
| 3 门禁 | 合并提交上临时干净树 `pivot2-wt/_m2i1-gate`（detached `402c27f`）跑 `bash scripts/done.sh` → **`DONE 8/8`**、`shape violations: 0`；日志 `.artifacts/m2i1/done-merge.log` |
| 4 构建与切换 | 同一临时树 `cd frontend && npm run build` 成功（`tsc -b && vite build`，2120 modules）；主树旧 `frontend/dist` 先打包 `.artifacts/m2i1/dist-before.tgz`；`cp -a` 到 `frontend/dist.new` 后 `mv dist dist.prev && mv dist.new dist` 原子切换；**未 reload nginx** |
| 5 真实入口实测 | 见下节，37/37 |
| 6 收尾 | 临时树已 `git worktree remove`；`frontend/dist.prev` 已删（`dist-before.tgz` 保留）；`scripts/wt.sh rm m2-ui` 成功（树 clean）；BOARD + AGENT_CONTEXT 已刷新 |

## 真实入口实测（只读）

- 入口：经本机 nginx 的 `https://franklynxu-any82.devcloud.woa.com/pivot2/`（`/etc/nginx/dsh-gateway/39-pivot2-frontend.inc`，`alias` 指向主树 `frontend/dist`），**不是 vite dev**
- 工具：本机已有 `/tmp/pw_venv/bin/python -I`，未装新依赖；脚本 `.artifacts/m2i1/acceptance.py`，结果 `.artifacts/m2i1/acceptance.json`，截图 `.artifacts/m2i1/shots/`（17 张）
- 结论：**37/37 通过**

| 项 | 1440×900 | 390×844 |
| --- | --- | --- |
| 任务墙（浅 / 深） | 零溢出 | 零溢出 |
| 已完成卡详情（浅 / 深） | 打开「查 t8-smoke 负责人」详情，零溢出 | 同左，零溢出 |
| 展开对话（浅 / 深） | 12 个回合，零溢出 | 12 个回合，零溢出 |
| 设置（浅 / 深） | 打开，零溢出 | 打开，零溢出 |
| `console.error` / `pageerror` | 0 | 0 |
| 非 2xx 请求 | **0 条** | **0 条** |

- 非 2xx 清单：**空**。加载、打开详情、展开对话、打开设置、切换主题、打开 Magpie 工作台，全程没有任何 4xx/5xx，也没有资源 404（`index.html` 与 `assets/index-VxBvwvNu.js` 均 200）。
- **Magpie 工作台**（1440×900 实测）：点击顶栏「Magpie 工作台」→ `GET https://franklynxu-any82.devcloud.woa.com/pivot2/api/v1/user/workbench` = **200**，body `{"embed_url":"/magpie/","open_url":"/magpie/","state":"ready","message":"本机 Magpie 官方工作台；请在下方官方页面自行登录。"}`；弹层内嵌官方 `/magpie/` 页面已渲染（截图 `1440x900-dark-05-workbench.png`）。**真实入口是 `ready`，与 m2-ui 卡在 vite 预览下记录的 403 / `unconfigured` 不同**——那条 403 来自 dev 预览链路，不是现网入口。
- 全程只读：未发消息、未派任务、未点批准 / 驳回 / 中断；未打印 PIN、会话、令牌或 VNC 密码。

## 运行状态前后

| 项 | 开工前 | 收尾后 |
| --- | --- | --- |
| 8441 PID | `3298030` | `3298030` |
| Worker PID | `3298109` | `3298109` |

未重启 8441 / Worker，未改 nginx 与 `/etc`，未 push。

## 回滚（已写清，未实跑）

```bash
cd /data/workspace/TencentProject/pivot2

# 1) 只回滚静态包（不动 git）
mv frontend/dist frontend/dist.bad
tar -xzf .artifacts/m2i1/dist-before.tgz -C frontend   # 还原 2026-12-04 19:44 的旧 dist

# 2) 回滚合并提交（保留工作区内容）
git revert -m 1 402c27f
```

说明：`dist-before.tgz` 是切换前主树 `frontend/dist` 的完整快照；nginx 直接 `alias` 该目录，**回滚不需要 reload nginx**。`git revert -m 1` 之后需要重新 `npm run build` 并再次替换 `dist`，否则页面仍是新包。

## 需决策

| # | 事项 | 本卡做法 |
| --- | --- | --- |
| 1 | 390×844 下没有「Magpie 工作台」入口 | 这是 m2-ui 自身设计（`frontend/src/styles/shell.css` `@media (max-width:560px)` → `.icon-btn--text { display: none }`），不是上线回归；本卡未改源码，如实记录。是否给手机端补入口由前端卡决定 |
| 2 | `wip/m2-0` worktree 在 `wt.sh ls` 中显示 `dirty` | 不属本卡范围，未碰、未 stash、未 reset |
| 3 | `wip/w0`（worktree `pivot2-wt/w0`）在本卡期间出现于 `402c27f` | 不属本卡范围，未碰 |
| 4 | m2-ui 验收文档「需决策」11 条：vite 预览下 workbench 403 | 现网真实入口已实测为 200 / `ready`；该条只对 dev 预览链路成立 |
