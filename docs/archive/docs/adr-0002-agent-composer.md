# ADR-0002 · Agent Composer、私有附件与持久回合

| 状态 | Proposed |
| --- | --- |
| 日期 | 2026-12-03 |
| 批准人 | 待批准；本 ADR 不代表 Accepted |

## 背景与边界

共享 `MissionComposer` 需要真实资料、结构化任务目标、可核对收件和精确回合停止。参考指定 OpenCode 提交的交互，不引入 SolidJS、OpenCode SDK、聊天运行时或第二队列。保留总控台、九表、六类 SSE、四个任务折叠字段与 Magpie 选模；旧仓、真实 Magpie/模型/Worker 不在本轮操作范围。

## 契约与持久回合

- `POST /api/v1/user/messages` 固定接收 `{client_message_id,text,task_ref,attachments:[{handle}]}`。文本、目标及有序 handle 经脱敏/规范化后计算请求 hash；同 ID 同内容返回原回执，不同内容返回 409。回执含原 client ID、message ID、稳定 turn ID、持久状态及 duplicate。
- 一条用户消息一个回合。收件时由持久 message ID 派生 `turn_id`，写入现有 `messages.turn_id`。现有唯一约束和事务锁处理首次并发；现有 `idempotency` 保存请求 hash/回执。
- 现有 `settings(namespace='turn_owner')` 保存执行 owner、attempt 和到期时间。FIFO 只认领一个消息，首次 pending 认领也冻结租约；跨进程竞争靠数据库行锁/CAS，不靠前端防抖或进程内锁。长模型调用按同 owner/attempt 续租，只有过期 owner 可恢复并递增 attempt。
- 模型/文件读取在数据库事务外。一次 `Ledger.commit_turn` 原子提交该消息的回复、任务/Job、门禁/偏好、事件及幂等结果；只完成目标消息。提交后仍只发布 message/task/gate/turn 等现有事件。
- 停止必须带 turn ID 并校验会话。同一持久事务记录 stop 并将未终态消息置为 aborted，随后仅取消该 turn 的 Runner task；提交事务再次检查停止。迟到模型效果不派单，下一轮不继承停止。已提交结果只报告真实终态。启动与周期恢复只处理 pending/过期 owner。
- 主脑模型在收件时以受控 `model` block 冻结；后续修改选模不影响已排队回合。终态按 turn ID 同步到对应 Composer，不把旧 turn 的派单/停止显示到新回合。

## 目标与上下文

`task_ref` 属于单条消息，不写会话全局焦点。服务端验证任务归属；目标任务以有界折叠字段注入该回合。引用可用于查询，不自动重跑；只有明确 `continue_task` 且目标可续作、原插件/权限匹配时才沿原任务及门禁继续。不能续作时本回合不产生新任务。

## 私有附件生命周期

- 支持 PNG/JPEG/TXT/Markdown；最多 4 份、合计 8 MiB、单份文本 64 KiB。服务端按实际字节解析格式，不信任 MIME/后缀；文本严格 UTF-8。
- 文件在独立私有目录，以至少 128 位随机 handle 命名，原子写入、限制权限。`settings(namespace='attachment')` 保存会话、媒体类型、digest、大小、安全显示名、期限、绑定消息；不保存文件字节、base64、任意 URL 或宿主路径。
- 上传和消息收件分离。只有同会话、未过期且未绑定的 handle 可绑定；绑定随消息事务永久生效。移除/取消后迟到上传不得恢复；过期清理仅删除仍未绑定对象，已绑定附件不随停止、失败或 Job 结束删除。
- 文本/图片实际进入主脑出站内容。base64 仅存在于临时图片请求，不进账本、快照或 SSE。模型图像能力/输入预算未知或不满足时明确失败，不静默降级或截断。
- Job envelope 冻结受控 handle，并纳入 envelope hash。Worker 读取需要 HMAC、精确 Job/fencing、有效租约、活跃任务及该 Job 的引用；下载验证 digest 后物化为 Job 隔离只读文件。执行器显式声明附件能力，未接通即拒绝派单，不回退成无附件成功。

## 前端与恢复

主输入与任务详情分别有草稿、附件、目标及在途提交。提交快照在首次请求前生成并固定 client ID；结果不明先快照对账，再原 ID 重试。成功只清已提交修订，失败恢复不得覆盖后来输入。仍只有 `transport.ts` 发网络请求；SSE 使用 session 过滤与 cursor 续传，快照校准活动回合。任务卡取消不等于回合停止。

## 新增概念

仅新增用户 API 的 `AttachmentRef`、收件/停止 DTO、私有附件 handle，以及 Ledger 内部回合提交计划/执行租约元数据。无新表、新 SSE、新任务状态、新 Router 决策、新前端依赖或附件平台。跨会话任务/门禁/产物读取、SSE 和查询投影均按会话封闭，不能经随机 ID 旁路。

## 删除概念

删除会话级 pending 消息拼成单回合、会话级内存停止、任意附件元数据入账本、任务详情用文字预填表达目标，以及附件任务的未知执行器 fake 降级。

## 行数与回退

不提高 `shape_budget.json`。最终合并工作树（含并行 Magpie/总控台改动）实测：核心 `4079`；`pivot_ai` 111、`pivot_loop` 158、`pivot_ledger` 1583、`pivot_tools` 45、`pivot_app` 1535、`pivot_worker` 647；前端 TS/CSS 合计 2313，其中 CSS 449/4 文件；测试 1619。九表、四个折叠字段、六类 SSE 与既有预算均保持。回退仅撤 Pivot2 的 Composer/附件适配、用户/Worker 路由及持久回合改动；保留 ADR-0001 和现有 Magpie，不删除已绑定用户资料，不操作旧库/旧服务。真实模型与真实 Worker 未另获许可均记「待实测」，隔离测试不冒充真实通过。
