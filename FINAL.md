# FINAL · UX-ONE 交互全覆盖

**ALL_GREEN · 现网已上线** `https://franklynxu-any82.devcloud.woa.com/pivot2/`

## 六关 + 乔布斯级判分

- G0 出处 / G1 门禁 / G2 逐帧 / G3 录像 / G4 对照 / G5 干净：**全 pass**。
- J1 几何 / J2 字重与排版 / J3 动效 / J4 无死状态与多余装饰 / J5 四视口主题一致 / J6 matrix 全条目五分支：**全 pass**。
- 三波门禁日志：`wave-C1/`、`wave-C2/`、`wave-C3/` 各 `DONE 8/8`；主树 `done-final.log` `DONE 8/8`；shape 0、48/48 前端测试、`test_m22_frontend.py` 7/7。

## 8 段 webm

- 状态录像：4 组代表性状态 `full/video-state/state-*.webm`（304 组逐帧证据）。
- 操作录像：`video/operation-1440x900-light.webm`、`-dark.webm`、`operation-390x844-light.webm`、`-dark.webm`。
- 逐步截图 `operation-shots/` 68 张；对照图 `compare/` 6 张；`OPERATIONS.md` 68 步零 FAIL。

## OPERATIONS 摘要

打开→输入→附件→发送→回合→对话→卡片→弹窗→门禁→中断→重试→断线重连→主题→设置→工作台→搜索→命令板，17 步 × 4 视口主题。每步含操作/元素/为什么（matrix id + ui-explore file:line）/期望迁移/实测迁移/截图/帧号/结论；顺序理由、覆盖率、`page.route` 补齐项均写在文末逻辑分析。

## 逐帧抽样与 matrix 全量结果

- 每条 ≥12 帧@50ms 即时落盘，断言相邻帧变化、末 3 帧收敛、reduced-motion 静止、无溢出/截断/空白状态行、文案逐字、对比度≥4.5、触控区、`console.error`、非 2xx、写请求 0、真模型 0、PID 与 dist 指纹。
- `matrix-results.json` 304 条 **零 FAIL**；分支 normal 61 / waiting 62 / failed 61 / disabled 60 / offline 60；三波 C1 148 / C2 96 / C3 60。

## 门禁日志、dist 指纹、回滚

- 证据目录 `.artifacts/ux-one/`；`acceptance.log` = **37/37**，零 console.error / 非 2xx（历史 404 单列：本轮无 404）。
- dist 前 `index-DPj_aEji.js`（`3d1977fc…`）→ 后 `index--BeFnLfG.js`（`8ccea2a9…`）；备份 `dist-before.tgz`；临时树 `deploy-build.log` 后原子换。
- 回滚：`tar xzf .artifacts/ux-one/dist-before.tgz`；8441/Worker 未重启（PID `1657210`/`1657463`），nginx 未改。
- 已知偏离：原型 3 列/hero/调试演练条/B/C 色板/假模型目录不照搬；U1 官方 2 列+归档、320 卡、820 dock、298×156 sheet 为准；详情见 `copymap.md`。

## 逐条「照抄/因官方几何未照抄/出处」

| 项 | 结论 | 出处 |
| --- | --- | --- |
| 6 任务态 / 3 门禁全决策 / 回合 5 态 / 6 SSE / 3 kind / 409 幂等 | 照抄 | `ui-explore/js/kernel.js:178,205,345`、`docs/adr-0004-card-actions.md` |
| 输入舱 renderStatus / send-stop / 失败留草稿 / IME / @ / 历史 / 附件 | 照抄 | `ui-explore/js/app.js:626-865` |
| toast 2200ms、25 组时长缓动、reduced-motion | 照抄 | `ui-explore/js/app.js:1017`、`styles/app.css` |
| 顶栏 / 设置 / 工作台 / 命令板 / 焦点归还 / lightbox | 照抄结构与词表 | `ui-explore/js/app.js:221-330,915-1017` |
| 卡片 320、dock 820、host 320×240、sheet 298×156@(11,40)、underlay 304×224@(8,8)、31 个 12px 图标 | 照抄 U1 官方几何 | `docs/u1-verification.md`、标本 `spec*.png` |
| 原型 407 卡 / 3 列 / hero / 调试演练条 / B·C 色板 / 假模型目录 | **因官方几何未照抄** | `pivot2-lab/ux-states/copymap.md` |
| 色板只 tokens.css、字重仅 400/500、4 CSS 文件、单文件≤300 行 | 照抄硬约束 | `scripts/check_shape.py`、F1–F6/G8-T6 |

## 所用工具

`/tmp/pw_venv/bin/python`（Playwright 1.49 + Pillow）、chromium-1148、`ui-explore` 权威成品、`pivot2-lab/ux-tools/` 的 pixelmatch/pngjs（PIL ImageChops 回退）、vite dev 4176 连 8441 只读真数据、`record_video_dir`。**未用 ffmpeg 拼 PNG、未改 `frontend/package.json`、未新增表/PIVOT_*变量/SSE、未碰后端包/scripts/contracts/nginx、未重启 8441/Worker、未合 main、未 push、未用 volcengine/***。
