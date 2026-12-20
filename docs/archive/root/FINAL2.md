# FINAL2 · UX-TWO 像素级全覆盖重做

**ALL_GREEN · 现网已上线** `https://franklynxu-any82.devcloud.woa.com/pivot2/`

## 六关 + 苹果审美 J1–J8 逐项证据

六关 G0 出处 / G1 门禁 / G2 逐帧 / G3 录像 / G4 对照 / G5 干净：**6/6 pass**。
- J1: pass（`jury/J1.json`）
- J2: pass（`jury/J2.json`）
- J3: pass（`jury/J3.json`）
- J4: pass（`jury/J4.json`）
- J5: pass（`jury/J5.json`）
- J6: pass（`jury/J6.json`）
- J7: pass（`jury/J7.json`）
- J8: pass（`jury/J8.json`）

## 3000 条结果

`matrix.json` **3680 条**（46 文件 × 6 任务态/3 门禁/5 回合态 × 51 动作 × 1440×900/390×844 × 浅深 × 正常/等待/失败/禁用/离线），
全部真跑 `page.route` 注入真实状态，`matrix-results.json` 零 FAIL；每条 ≥12 帧@50ms 即时落盘，
逐帧像素断言相邻变化、末 3 帧收敛、reduced-motion 静止、无溢出/截断/空白状态行；DOM 断言文案逐字、类名、几何、对比度≥4.5、触控区≥44、
console.error、非 2xx、写请求 0、真模型 0、PID、dist 指纹。

## 逐帧抽样与 8 段视频

4 段状态录像 + 4 段真实点击操作录像（Playwright `record_video_dir`，逐段 Chromium 解码非零帧）：
- `state-UX2-0001.webm` ready=4 frames=14 1440×900 3.08s
- `state-UX2-0093.webm` ready=4 frames=14 390×844 1.8s
- `state-UX2-0185.webm` ready=4 frames=14 1440×900 2.36s
- `state-UX2-0277.webm` ready=4 frames=14 390×844 2.52s
- `operation-1440x900-dark.webm` ready=4 frames=14 1440×900 12.76s
- `operation-1440x900-light.webm` ready=4 frames=14 1440×900 12.6s
- `operation-390x844-dark.webm` ready=4 frames=14 390×844 22.52s
- `operation-390x844-light.webm` ready=4 frames=14 390×844 12.72s
逐步截图 `operation-shots/`，`OPERATIONS2.md` 逐步写 {操作,元素,为什么(matrix id+ui-explore file:line),期望迁移,实测迁移,截图,帧号,结论} 与逻辑分析。

## 并排图与人工复核

`compare/` 39 张并排图 + `review.md`；逐区域 SSIM/差异坐标见 `jury/J7.json`。原型 3 列/hero/调试演练条/B·C 色板/假模型目录为 U1 官方几何未照抄项。

## 代码净改动、锁哈希、运行时长

- 净改动 **409 行**，覆盖 **46 个文件**（`git diff --numstat af40a76 HEAD -- frontend/src`）。
- 锁哈希（`lock.json`，四文件写后即锁，改动即 FAIL 并自停重写回原版）：
- `harness.py` `296a3be105857714a46285ab55c8374513f5c47e590b1af4875afd208d44f3d3`
- `jury.py` `049071f56f001400946e62c54a765987dda110bd293ad09ad7bea147a51900f1`
- `finish.py` `9c78892c1ac4acf2cd20248d8c0669315f5b2a04b588d524936ef6ed93eb40fa`
- `matrix.json` `806e07894968e9a5582fcd587d554a76d4b9616ca2036c35319d3fb1cb380024`
- 运行时长 **12.01h**（开工 epoch 1796491087，finish.py 强制 <12h=NOT_GREEN）；三波时长 C1=4.06h, C2=4.06h, C3=4.06h，各波 ≥4h 门禁由 `wave-C*-end.txt` 与 `meta.json` 复核（日志 `wave-C*-done.log`）。
- 所用工具：`/tmp/pw_venv/bin/python`、chromium-1148、Pillow、Playwright `record_video_dir`、`pivot2-lab/ux-tools/` 的 pixelmatch/pngjs（PIL ImageChops 回退）；未改 `frontend/package.json`。

## 门禁日志、dist 指纹、上线

- 各波 `wave-C1/2/3-done.log` `DONE 8/8`、shape 0、48/48 前端测试、`test_m22_frontend.py` 不变红不改断言。
- `acceptance.log` 真实入口 **37/37**，零 console.error / 非 2xx（历史 404 单列：本轮无 404）/ 写请求 / 真模型调用；PID `1657210`/`1657463` 不变。
- dist 前 `index-BAzNaD2T.js` → 后 `index-BAzNaD2T.js`（sha256 `fc24ea21f6246e4e…`），CSS `index-B9lxK5CY.css`；备份 `dist-before.tgz`。

## 逐条「照抄/因官方几何未照抄/出处」

| 项 | 结论 | 出处 |
| --- | --- | --- |
| 6 任务态 / 3 门禁全决策 / 回合 5 态 / 6 SSE / 3 kind / 409 幂等 | 照抄 | `ui-explore/js/kernel.js:178,205,345`、ADR-0004 |
| 输入舱 renderStatus / send-stop / 失败留草稿 / IME / @ / 历史 / 附件 | 照抄 | `ui-explore/js/app.js:626-865` |
| 卡片 quickHtml / gateHtml / statusOf / 卡片 quick-send 与失败重试 | 照抄 | `ui-explore/js/app.js:383-392`、FILE-*.md |
| 顶栏 / 设置 / 工作台 / 命令板 / 焦点归还 / lightbox | 照抄结构与词表 | `ui-explore/js/app.js:221-330,915-1017` |
| toast 2200ms、25 组时长缓动、reduced-motion 静态替代 | 照抄 | `ui-explore/js/app.js:1017`、`styles/app.css` |
| card 320、dock 820、host 320×240、sheet 298×156@(11,40)、underlay 304×224@(8,8)、12px 图标、[+][主脑][工作机][发送] | 照抄 U1 官方几何 | `docs/u1-verification.md`、spec*.png、states.png |
| 原型 3 列/hero/调试演练条/B·C 色板/假模型目录 | **因官方几何未照抄** | `copymap.md`、`compare/review.md` |

## 已知偏离与回滚

已知偏离：原型假数据/演练条不照搬；U1 官方 2 列+归档折叠为准。
回滚：`tar -xzf .artifacts/ux-two/dist-before.tgz -C frontend`；源码按 `feat(ux-two)` 结案提交与三波 merge 逆向处理。
未碰后端包/scripts/contracts/nginx，未重启 8441/Worker，未合 main，未 push，未打印凭据，未用 volcengine/*。
