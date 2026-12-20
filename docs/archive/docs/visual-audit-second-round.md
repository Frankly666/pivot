# 第二轮视觉审计记录

审计构建来自当前合并后的 `frontend/dist`，通过隔离只读 fixture 在 `http://127.0.0.1:19427/pivot2/` 提供。截图保存在仓库外层 `../visual-audit/`。

| 页面 / 状态 | 原问题 | 本轮改法 | 截图 | 是否改变布局 |
| --- | --- | --- | --- | --- |
| 工作台 / 默认 / 浅色 | 表面层级和状态色分散，普通卡片阴影偏重 | 统一 surface、文字、边框、强调、成功、等待、错误和焦点 token，普通卡片去阴影 | `desktop-1280.png`, `desktop-1440.png`, `desktop-1920.png` | 否 |
| 工作台 / 默认 / 深色 | 深色状态层级不够稳定 | 复用语义 token 和同一状态图标层级 | `unified-desktop-dark.png`, `unified-phone-dark.png` | 否 |
| 工作台 / 三种材质 | 材质 A 透明和模糊较重，B/C 与其他表面角色不一致 | 降低 A 的透明与模糊，保留弹层阴影，普通卡片使用边界和留白 | `material-A-light.png`, `material-B-light.png`, `material-C-light.png`, 对应 dark 截图 | 否 |
| 任务详情 / 执行进度 | 过程信息缺少稳定的当前阶段、动作、耗时、节点和工具摘要 | 新增 `TaskProgressStrip`，由真实任务投影、事件、gate 和连接状态派生 | `task-detail-progress-1440.png`，组件状态由 `task-progress.test.ts` 覆盖 | 否 |
| 任务详情 / 断线、等待、失败、完成 | 状态容易混为 spinner 或普通文案 | 使用断线、时钟、暂停、完成、失败图标和独立语义色，保留结果或失败原因 | `task-progress.test.ts`，TaskFlow / TaskTimeline 接入 | 否 |
| 手机工作台 / 375、390、430 | 需要确认底部导航、单列阅读和横向溢出 | 保留底部导航，收紧进度摘要和手机间距，长文本允许换行 | `phone-375.png`, `phone-390.png`, `phone-430.png` | 否 |

## 真实浏览器检查

- 真实生产构建已在隔离预览中加载。
- 1280×720、1440×900、1920×1080、375×812、390×844、430×932 均已截图。
- 6 个视口的 `document.documentElement.scrollWidth` 与 `innerWidth` 一致，未发现横向溢出。
- 浅色、深色和 A/B/C 三种材质均已截图。
- 任务详情抽屉已打开并确认标题、状态和流程线入口可见。fixture 返回空事件时，详情主体为空，因此进度摘要的状态变体使用单元测试和 TaskFlow 接入进行验证。

## 未覆盖

- 真实后端任务事件、真实执行器和真实 SSE 流式输出未在本轮隔离 fixture 中运行。
- 引导、安全访问、首次任务、设置、插件、定时任务、反馈、更新和 Magpie 的本轮截图沿用既有 `visual-audit/after` 取证，未因本轮任务进度改动重新逐页拍摄。
- axe-core、真实触控设备、系统键盘弹出和网络异常注入未在当前浏览器环境完成。源码保留 `prefers-reduced-motion` 分支，专项测试已覆盖状态计算。
