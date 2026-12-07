快速复核 pivot-agent-console 前端微交互与动画落地。

仓库 /workspace/pivot-agent-console，commit: 8753c37（仅 4 个 styles 文件）。
对照 /workspace/pivot-agent-console/_impl-briefs/motion-micro-2026-12-07.md
Claude 说明 /workspace/pivot-review/motion-impl-qa/NOTES.md
Codex 结论 /workspace/pivot-review/motion-impl-qa/CODEX-REVIEW.md

请只读快速复核，重点：
1) 未改列数 / 640·320·320×240 几何 / 无停止按钮
2) 新增 backdrop-in / dialog-in / sheet-in 与 hover/focus 微交互是否合理
3) prefers-reduced-motion 是否覆盖
4) Codex 中等级别项是否阻塞（顶栏 150ms、accent-hover 同值、card-action:hover 覆盖 primary）
5) 与等设计稿项（双列、卡片状态、输入复杂态）是否冲突

把结论写入 /workspace/pivot-review/motion-impl-qa/PI-REVIEW.md（中文，简短：通过项/残留/结论）。
