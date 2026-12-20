# 独立验收会话输出（脱敏）

[claude-code:unrecognized_model] {"model":"workbuddy/hy4std","query_source":"sdk"}
独立只读验收已完成，报告在私有目录 `REPORT.md`（`[private]/qa2/REPORT.md`，仅相对文件名引用证据）。

**结论：可发布（前端静态包层面）** — 构建 `index-Ae58WC6W.js`，真实入口验权通过、四视口无横向溢出、主要页面/抽屉/菜单/过滤/快捷键/焦点返回/断线恢复均实测正常；`.pivot-brief > summary` 展开后报告预览与 `.pivot-file-dl` 安全下载在 1440/820/390/320 全部成功（`failure=null`）。手机设置正文几何复验：390 为 `content 389×677 / inner 389×2518`，320 为 `content 319×533 / inner 319×2581`，`scrollWidth==clientWidth`。未发现粗糙错位、状态异常或 JS 崩溃。

**证据对照**：`first/*`（五视口标准 tour）、`runs/A-*.json`～`runs/H-*.json`、`shots/*`、`vid-*/*.webm`、`aggregate.txt` 等。28 个自建 run 中 `overflow>0` 为 0；全部请求为 GET，`blocked-read-only` 计数 0（未触发写请求，也未误判为后端异常）。404/403 来自现网控制面能力缺失，页面已有明确失败/重试文案，列为环境风险。

**改动**：无源码改动、无提交/推送/派单/发消息/持久配置/外部通信；只写了私有 700 目录的检查脚本、报告与证据（截图均脱敏遮罩）。

**未测（逐项列在报告中）**：所有业务写提交及结果、检查更新/更新下载/安装入口（本环境不可达）、首次使用引导（入口 meta 关闭）、pivot-check 任务写侧生命周期与实时 SSE 六态、含过期异常（nonce/429/接入码等）、长时断流与真实节点状态变化、404/403 端点恢复后的数据视图、非 Chromium/真机/拖拽与独立窗口、像素级视觉基准。另记录了 stage 脚本自身失败的补齐过程（`E/F/G/H` 四视口最终 `fails=0`）。
