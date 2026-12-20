# Pivot2 重构持续记录

更新时间：2026-12-20（UTC）

## 已完成

- Mac 本地入口、doctor、隔离数据库、前端热更新和拥有者登录已验证。
- 后端 `2356 passed, 23 skipped, 356 subtests passed`，前端 `167` 个测试文件、`1237` 项通过。
- artifact、发布传输、安装器、Worker、pinned coding、SA89、W1、acceptance、touchstone 和 ruff 门禁已通过。
- 前端动态页面增加局部加载错误边界，终端详情增加可见空状态和重试入口。
- 任务详情显式标记“已保留原交付”的协调重试事件，完成卡片不再显示为第二个失败结论。
- 正式控制器现在在健康检查和切槽验收时校验所有任务/job artifact 引用的实际摘要字节。
- 对话线程、每日对话、能力目录的读取增加 15 秒超时和可见重试状态，避免网络请求永久停留在加载中。
- 事件 payload 读取集中到 `pivot_ledger.event_fields.event_payload`，新增前端回归覆盖历史协调记录和懒加载错误边界。
- 本轮全量复验：后端 `2357 passed, 23 skipped, 356 subtests passed`，前端 `168` 个测试文件、`1239` 项通过，类型检查和生产构建通过。

## 当前真实结论

- `./pivot test shape` 仍失败。报告包含历史包规模、前端规模、第三方边界和大量 vendor unreachable 项，未通过删规则或放宽门禁处理。
- 当前 shape 报告为 725 项违规，其中 G7 vendor unreachable 383 项、CSS 未使用类 142 项、前端超长模块 75 项。检查器已排除有意独立运行的测试/声明文件，并按 Vite `@/` 别名追踪实际模块，门禁仍保持严格失败状态。
- 正式只读浏览器审计仍有旧版本证据中的导航卡 loading、历史 artifact 404、终端空白和窄屏验证不足。代码修复后需要部署到授权正式槽，再由独立验收重新检查。
- 正式历史数据仍有 artifact 引用缺口。新发布检查会拒绝带缺口的槽，恢复缺失文件需要在正式主机上核对既有持久备份，不能伪造报告内容。
- Playwright 浏览器模块在当前环境不可用，因此仓库浏览器用例只能记录 skip。真实 Chrome smoke 证据另存于 `visual-audit/` 和 `.artifacts/mac/`。

## 下一步

1. 在授权正式主机核对并恢复缺失 artifact，重新运行只读 release check。
2. 以本分支构建的槽部署后，独立复测导航、报告预览/下载、终端和窄屏交互。
3. 取得 Playwright 运行环境后执行完整桌面、窄屏和移动回归。
4. 继续按功能边界拆分超长生产模块，保持现有契约测试和 shape 门禁原样有效。

## 2026-12-20 08:19 UTC 验证快照

- `./pivot build` 生成版本 `2.0.20261220082720550591`，build/commit `dec243416b0ad7dbd7c246f4ea5138fe73d69460`，制品摘要 `38593eb321ee303f4e79d707fd0706f244b45da4685bf9ec68fa7ecf043afacd`，制品保存在本地 `.artifacts/release/`。
- 在发现历史 artifact 缺口前，`./pivot release --check` 曾通过 Worker 心跳和受保护路由检查。当前重复检查会按设计拒绝 `artifact_gap`，不会把缺口写成通过。
- 随后尝试 `./pivot release --drill`，发布前置检查因正式历史 artifact 缺口安全拒绝，未发生正式写入、切槽或重启。正式槽当前仍是旧版本，独立浏览器复验仍待 artifact 问题处理并授权发布后进行。
- 按用户继续执行要求，只恢复了旧集成持久目录中摘要完全匹配的 `c43c…f18c` 报告到正式 `PIVOT_ARTIFACTS_DIR`，并复核为 17/18 个引用可验证。另一个 `7305…d389`（81 字节）在整台主机上没有同摘要备份，发布仍被 `artifact_gap` 正确阻断。期间曾短暂写入错误的 `production/blobs` 路径，已校验后删除，正式目录仅保留正确副本。
