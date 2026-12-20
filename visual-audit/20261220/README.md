# Pivot2 前端重构证据索引（2026-12-20）

所有图像、视频和 JSON 均来自真实同环境验收。证据已去除地址、身份、任务标识和凭据。`/tmp/p2-redesign/` 下的原始检查目录只保留在本机，不作为公开交付物。

- `inventory/` 静态覆盖清单。`controls.tsv` 947 条控件声明，`icons.tsv` 471，`shortcuts.tsv` 337，`states.tsv` 3276，`modules.tsv` 532，`transport.tsv` 84，`styles.tsv` 84，`tests.tsv` 834。静态声明不等于运行时通过。
- `independent/` 最新独立 Hy4 只读验收证据。五个视口各 21 张阶段截图、操作视频、`tour.json`，另有 `geometry.json`、`targets.json`、`details/`、`filters/`、`axe/`、`machine/`、`REPORT.md` 和 `files.tsv`。
- `dispatch/` 真实 Worker 派单、状态回传、报告预览和安全下载截图、视频、网络、控制台及 `corroboration.json`。`flow.json` 记录 created、leased、progress、artifact_registered、completed 与 Worker 匹配。
- `engineering/` gate7 工程检查、外观偏好、浏览器标准流程、axe 结果和几何结果。
- `versions/` 基线、RC1、RC2、RC3、RC4 的独立报告与对照证据。早期肯定只适用于各自只读范围，均不能替代最终发布结论。
- `media-audit/` 对全部交付 PNG 和 MP4 做的 OCR 敏感信息扫描。最终结果为 0 个命中。

视频索引

- `dispatch/dispatch.mp4` 真实派单到完成
- `dispatch/report.mp4` 报告预览、下载、焦点回退
- `independent/1440-light.mp4`、`independent/820-light.mp4` 标准桌面和窄屏操作片段
- `engineering/appearance/preferences.mp4` 外观、材质、密度和辅助功能偏好

原始日志含更多网络路径和环境细节，只存在私有临时目录，不复制到工作区。
