# 3.9 内部协调契约

全局 lookup 可传 task_id、query 或 queries。operation 为 pause 或 cancel 时只查本会话目标并提示确认，不能改变任务。dispatch.continue_task 单独使用，要求同一会话、同插件、原卡未取消。协调卡事务内转入卡收件箱，沿用原模型与权限。旧式卡在全局仅引导进入原卡，显式引用才可按原权限继续。卡内只读查询 action=lookup 不确认在途唤醒，不派工。

新派单 after_task 指一个先行卡，after_tasks 按数组声明完整前序，批内编号从 @1 开始且只能引用前项。references 是已发布的任务 ID 与 SHA-256 对。同卡父件可用 parent_job_id 或 parent_job_ids，所有父件都要通过当前版本与登记校验。依赖未就绪时等待，缺件进入确认。原任务确认框可按“补充来源：tsk_编号，tsk_编号”追加已完成来源，重新绑定并验证。不能借此跨会话或自动忽略坏件。

交付清单在 tasks.dispatch_spec.requirements，作业版本在 jobs.envelope.revision。承诺按 id 合并，不能自行删除或降低凭据要求。完整原文决定撤销，旧回执受租约与版本约束。执行事实须给核查项、观测或结论依据，标题和纯声明不能证明履约。文本报告按登记、校验和、范围、数量与原始数据复核。该检查无法证明任意自然语言结论正确，仍须核对正文。对外 HTTP 字段保持兼容。
