# Pivot 架构探索与 Gemini Carbon 二次审核交接

2026-12-23 · 供接手工程师独立复核 · 仅增加本文，未改产品、测试、部署或依赖。本文补齐现有 ADR 没有覆盖的版本身份、跨仓接口和实验反证。复核完成后将已采纳决策写回对应 ADR，同次归档本文，不再维护两套路线图。

## 0. 先做决定

**建议保留一个 Pivot Web、一个负责持久状态的 Ledger、按需要部署的 Worker。继续在现有仓库做模块化单体。暂缓把 Pivot 整体移进 DSH。** 用户只需要开发和维护一套工作台。DSH 先作为可选的无界面执行器候选，未通过契约实验前不进入安装依赖。

最影响后续迭代的是一条业务变更需要同时修改多少个相互依赖的模块。三个可验证的例子是在旧协议中追加执行器会使旧设置页拒收整份数据，任务历史增长可能封住托管更新入口，业务报告措辞会进入 Ledger 的交付判定。把目录切得更碎无法消除这些依赖。

**当前上线建议为暂缓放行。** 先查清新增失败，验证副作用恢复和正式安装，再选一处扩展边界做减法。可先交付修复，不把 DSH 接入、Orca 清理或通用插件平台列为上线条件。后续代码工作归 Gemini Carbon。本轮二审允许推翻任一建议，结论须能被下面的实验推翻或支持。

**最短阅读路径**　先按本节确认版本，结合第 8 节的命令和附录复核第 1 节的争议。再看第 3 节的方向选择、第 5 节的任务拆分和第 8 节的放行条件。第 2、4、6、7 节用于审核时查证。

### 交接入口与证据等级

|角色|远程分支和固定提交|用途|
|---|---|---|
|A 原始基线|`feat/ui-polish-orca` · [52edb9b8e55831928509fb446be9de71f68c8dd5](https://github.com/Frankly666/pivot/commit/52edb9b8e55831928509fb446be9de71f68c8dd5)|树 `9dce960afbb34f8867eb2e0cdcf32b630ade2505`，只从这里认定历史问题|
|B 优化版|`fix/kernel-reliability-52edb9b` · [d38a507401a84ee8a190cd08981b98a87e4d97da](https://github.com/Frankly666/pivot/commit/d38a507401a84ee8a190cd08981b98a87e4d97da)|树 `a952e6889725240d4ebbaaa2ea0d4039d7d92c6f`，父提交 A，本文分支直接基于 B。A 至 B 共 36 文件，+880 / −246|
|Q 独立验收|`test/pivot-kernel-full-regression` · [a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5](https://github.com/Frankly666/pivot/commit/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5)|父提交 B，增量为 `tests/qa_kernel/` 下 17 个文件。单独运行，禁止混入 A/B 统计|
|D 外部参照|[deepseek-ai/deepseek-harness · 9e7a095](https://github.com/deepseek-ai/deepseek-harness/tree/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b)|只比较这个快照的扩展机制与协议，不推断其他版本行为|

历史本地提交 `52aa7dcf28786444d89ae6a4e30a1fc0cc0d2278` 与 B 的代码树相同，提交身份不同。远程验收固定 B，不要求找回旧的三段提交或 bundle。本文分支多了一个文件，整树自然与 B 不同。历史验收报告的“优化版本拿不到”已被当前的远程对象核对结果取代。若远端分支移动，先记录差异，保留固定版本作对照。

在本仓库根目录运行以下只读核验。`git fetch` 只更新本地远端跟踪引用。缺少对象时停下标 BLOCKED，不能换用 main。

```bash
(
set -eu
git fetch origin feat/ui-polish-orca fix/kernel-reliability-52edb9b test/pivot-kernel-full-regression docs/gemini-carbon-handoff-52edb9b
A=52edb9b8e55831928509fb446be9de71f68c8dd5
B=d38a507401a84ee8a190cd08981b98a87e4d97da
Q=a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5
test "$(git rev-parse "$A^{tree}")" = 9dce960afbb34f8867eb2e0cdcf32b630ade2505
test "$(git rev-parse "$B^{tree}")" = a952e6889725240d4ebbaaa2ea0d4039d7d92c6f
test "$(git rev-parse "$B^")" = "$A"
test "$(git rev-parse "$Q^")" = "$B"
git diff --shortstat "$A" "$B"
git diff --name-status "$B" "$Q"
git ls-remote origin refs/heads/docs/gemini-carbon-handoff-52edb9b
)
```

- **源码**指在 B 追到调用点或数据约束。A/B 差分另标。**隔离**指本轮实际运行的纯函数、输入替身或静态计算，只证明写明的那一段。
- **转述**来自 Q 的[验收报告](https://github.com/Frankly666/pivot/blob/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5/tests/qa_kernel/report/FINAL-REPORT.md)、[机器可读结果](https://github.com/Frankly666/pivot/blob/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5/tests/qa_kernel/report/FINAL-REPORT.json)及[缺陷表](https://github.com/Frankly666/pivot/blob/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5/tests/qa_kernel/report/BUGS.csv)。报告引用的原始 `evidence/` 日志未随这 17 个文件提交。**待证**必须由接手人补实验。
- 本轮环境缺 PostgreSQL、完整 Python 与前端依赖。`./pivot check` 在安装构建依赖 `setuptools>=68` 时失败，未到实际套件。没有跑真实模型、完整回归、真实浏览器端到端测试、Mac 或 CVM。下面的预期结果均不算通过。

## 1. 二审先解决证据冲突

Q 的整体裁决为 NO-GO，Mac 证据不足，CVM 发布裁决 NO-GO，两台实机流程均 BLOCKED。Q 正文明确未发起真实模型推理。报告中的 55 个任务、20 个浏览器场景和 300 条 QA 通过，均不能证明真实 hy4、部署或独立回归文件已通过。务必保存 pytest 收集清单，解释汇总与 BUG-01 独立失败是否来自不同批次。

|Q 的观察|本轮交叉核验|二审动作与验收|
|---|---|---|
|后端 A 13 败 / 2372 过，B 17 败 / 2382 过|报告归因新增 4 条，Daily 包含在四条内。数量差本身无法证明具体用例集合|同依赖同数据种子，对比收集清单、失败 nodeid、异常栈与跳过原因。每项标产品回归、历史失败、测试契约漂移或环境阻塞|
|前端两树均 2 败 / 738 过|Q 指向 `sa45-settings-multica`、`worker-readiness`，与下文第五执行器实验分开|固定前端锁文件、时钟与状态输入，记录两树具体断言。已有失败仍阻塞全绿声明|
|shape 189/190 → 191/190|隔离执行 `check_python`、`check_budget`、`check_frontend`，逐路径代入 A/B 源文件，复得 189 与 191，未运行依赖 ORM 的 `check_concepts`|新增两处 62 行函数，见下。Q 的 18308 是冻结预算引用，实际 A/B `core_total` 为 20049 → 20275|
|快检与全测未绿|[scripts/dev.py](../scripts/dev.py) 的 fast 仅有 ruff、shape、typecheck、frontend|后端、构建、浏览器必须单跑。不得改基线、跳过断言或用报告总通过数签字|

### 1.1 Daily 的 409 是哪次请求

**高优先级待证。** [daily_config.py](../pivot_app/daily_config.py) 的 `_write_proposal` 锁定消息并按提案 ID 替换一个 block。外部安装先持久化 `applying + operation_id`，释放事务执行，再锁回消息，按操作 ID、状态和摘要校验后完成。`_check_pending` 只拦截 `applying/uncertain`。`claim` 对 `applied` 返回原 block。此处查找键是会话和提案 ID，不能直接套用通用 command_id 结论。

[仓内测试](../tests/test_daily_config.py) 的 `test_daily_proposal_claim_is_durable_and_preserves_siblings` 在 `resume.set()` 后写了 `assert apply("a") == future.result()`。Python 先求左值，第二次 apply 可以抢在首次 finish 提交前。[Q 的独立测试](https://github.com/Frankly666/pivot/blob/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5/tests/qa_kernel/test_qa_regressions.py) 先等 future 返回再重放，时序不同。前者存在竞态并不能解释后者报告的失败。

本轮用源码中的 `_apply_once`、`_check_pending` 和 LedgerError，内存替换 `_write_proposal`，在 finish 前设线程屏障。实测屏障前 409 `verification_pending`，放行并等 future 后重放得到相同 applied，执行计数 1。未覆盖数据库隔离、事务提交、序列化或 HTTP。

**裁决方法**　在真实 PostgreSQL 分别锁定执行中、提交完成后、外部成功但 finish 未落库三个时刻。每次用独立连接读取 block、operation_id 和同消息兄弟提案，记录外部调用次数。前者应明确待核对，中者应原样返回且总调用一次，末者禁止无证据重试。若中者仍 409，先保存两条事务时间线、实际读取状态和栈，再改产品。若仅左值抢跑，分开写并发断言与完成后断言，保留原有兄弟提案和超时检查。未知结果没有可验证恢复路径时，单独立项，不能按超时自动清空。

### 1.2 另外三项与 shape

- [test_pinned_coding.py](../tests/test_pinned_coding.py) 中 `test_formal_clarify_keeps_original_coding_pin` 和 `test_clarify_decision_replay_is_for_the_requested_gate_only[False]` 要对照真实 `guard.awaiting_verification(db, task_id)` 的 SQL 语义。分别构造本卡、他卡、已关闭及待核对 Gate，先证明 PG 行为，再纠正 Store/GateRows 替身。
- [test_scopes.py](../tests/test_scopes.py) 的 `test_probe_fuse` 仅把 job 改成 leased。[probes.apply](../pivot_ledger/probes.py) 需要 fence 一致，`current_lease` 还要求非空 token hash 和未来到期时间。用实际 claim 构造正例，补过期和旧 fence 反例，断言 Gate、事件和重试次数。返回 True 也可能表示忽略旧请求。
- [check_shape.py](../scripts/check_shape.py) 的 `_ratchet_key` 把多条 G6 合到同一文件键，故无新键也会超总数。逐函数比对确认 [main._runtime](../pivot_app/main.py) 从 59 到 62 行，[Ledger.expire](../pivot_ledger/api.py) 也增至 62 行，阈值 60。把过期租约转移保留在同一事务内，把后台循环和清理放回各自生命周期。对比原始违规多重集，目标两处均消失，不靠挪空行、抬阈值或更新冻结文件。

## 2. 运行链和不可放弃的所有权

以下是 B 的主要路径。实线表示调用或持久化，虚线表示通知。浏览器渲染、进程通知和数据库提交有各自的时间线。

```mermaid
flowchart TD
  UI["唯一 Pivot Web"] --> API["消息与操作 API"]
  API --> ML["Ledger 消息与租约"]
  API -.-> R["TurnRunner 与协调器"]
  ML --> R
  R --> TC["Ledger 提交计划"]
  TC --> DB["PostgreSQL 任务、作业、门禁"]
  W["Worker 领取与执行"] --> P["placement 与 guard"]
  P <--> DB
  P --> W
  W --> E["执行器与本地回执"]
  E --> P
  DB --> V["快照与分页"]
  V --> UI
  TC -.-> S["进程内 SSE"]
  P -.-> S
  S -.-> UI
```

|责任和源码|已确认的边界|必须补证的反例|
|---|---|---|
|[用户入口](../pivot_app/api/user.py) → [messages](../pivot_ledger/messages.py) → [schema](../pivot_ledger/schema.py)|普通 Web 归 `user:primary`。`lock_scope` 后按会话和 client_message_id 查重，数据库唯一约束兜底。请求摘要覆盖正文、任务、附件及可选模型、优先级、项目、Daily 模式。显式模型覆盖与服务器默认值有别|同键不同内容应 409，同请求因默认模型切换重发仍应命中原回执。不得把客户端每次重试变成新 ID|
|[runner.process](../pivot_app/runner.py) → [commit_turn](../pivot_ledger/turn_commit.py)|消息是 pending → processing → done / failed / aborted。claim 默认 300 秒，owner、attempt 和期限校验。提交锁消息，终态去重并检查停止。消息提交和调度通知可分离，启动及周期 recover 接管|旧 owner 迟提交、停止与提交并发、事务成功但唤醒丢失。停止 Turn 和取消已派 Task 分开验收|
|[decision](../pivot_app/decision.py) → [routing](../pivot_app/routing.py) → [turns](../pivot_app/turns.py)|Answer 可带 0–8 个 dispatch。`same_card` 要求单项续办且来源一致，另有旧卡分支。由 task_ref、continue_task、插件和状态决定续作|先查 Message、Turn、Task.created_by_turn、Job，再查前端 key。一个 Turn 允许多张卡。只有同一逻辑派单多建才是重复，不能加 turn_id 全局唯一|
|[coordinator.decide](../pivot_app/coordinator.py) 与 runner|主循环和协调循环的 `run_turn` 上限分别为 4 与 8 轮，各有两次尝试的代码路径。局部轮数无法界定整张卡的跨 wake 成本|按 task 汇总唤醒、模型请求、token、同一计划摘要和工具调用。重复计划无进展时要求人工判断，先确认现有防重复规则覆盖范围|
|[placement.claim_job](../pivot_ledger/placement.py)|全局事务 advisory lock 后查总配额与 Worker 容量。资格预过滤，优先级数值小者在前，同级偏好同 worker_id，随后按创建时间和 ID，锁 Task 与 Job，跳过已锁行，窗口 20，初始租期 120 秒|偏好不保证沿用同一进程、模型上下文或抢占。构造前 20 条后置检查不通过且第 21 条可领，跟踪低优先级最长等候|
|[host](../pivot_worker/host.py) → [receipt](../pivot_worker/receipt.py) → [guard](../pivot_ledger/guard.py)|心跳与子进程输出并发，完成要合法终结回执和零退出。终结事件先尝试落本地，重放原 event_id。每轮最多取 4 个，超过 300 秒会删除。Ledger 查事件、身份和 fence|模拟存储不可用、回执已入库但 ACK 丢失、旧租约迟到。数据库去重不保证外部操作恰好执行一次|
|`release_or_fail_job` → [tasks](../pivot_ledger/tasks.py) → `Ledger.expire`|只读作业最多 3 次尝试，退避 30、120 秒。有副作用的作业不自动重跑，协调卡开启 `verify_effect`，需明确确认未执行才允许再试|若实际已成功但回执缺失，验证是否存在凭证补记和结束路径。证据不足维持待核对，取消不能宣称撤销外部结果|
|[sse](../pivot_app/sse.py) → [transport](../frontend/src/lib/transport.ts) → [store](../frontend/src/lib/store.ts) 与 [views](../pivot_ledger/views.py)|每进程 epoch、500 条缓冲。缺口或代际变化触发 resync_required，临时活动无持久事件 ID。快照取最近 40 消息及活跃、历史各最多 50 卡|数据库提交后发布前崩溃、慢快照晚于终态、分页窗口外记录被误删。多 Web 进程下的收敛需实测|

**状态字典已经漂移。** [types.JobStateEnum](../pivot_ledger/types.py) 只有 pending、leased、done、failed、dead，`guard.py` 和 `probes.py` 写入 blocked，`placement.py` 也读取它。schema 里字段为字符串。二审先对比迁移、线上只读分组样本、所有写点及 DTO，确认 blocked 是否为合法持久态。若合法，补齐实际枚举及行为测试，替换 shape 里单纯计数的限制并验证未增加新业务态。不能据枚举直接清洗旧行。迁移以 [0001 到 0004](../migrations/versions) 为起点，空库升级和旧库升级分别比较约束、索引与历史行投影。

## 3. DSH 可借鉴什么，什么条件下才改变路线

|方案|首个可交付结果|额外责任和否决条件|建议|
|---|---|---|---|
|Pivot 独立，沿用 Web 与 Ledger|现有用户原入口继续完成工作|需自行维护生命周期、类型和兼容性|默认路线|
|Pivot 调用 DSH headless|原卡中由新执行器完成一个只读任务|需处理进程退出、事件翻译、能力探测、存储、取消及成本|前置契约通过后再做可移除试验|
|以 DSH 为唯一外壳，Pivot 变成后端服务和界面插件|仅做一个任务面板可演示|仍需证明会话映射、历史接管、审批、终端、附件、更新、断线及两端安装。保留原工作台再同步开发会产生双入口|当前暂缓。除非产品明确放弃独立入口且可整体验收迁移|

**对照源码。** DSH 的 [Cordis 生命周期](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/docs/cordis-primer.md)、[插件发布与兼容](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/docs/user/develop/basic/publish.md)、[UI 插槽](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/client/ui-slots/README.md) 和 [日程插件](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/client/ui-schedule/src/client/index.ts) 说明能力可以声明依赖、随宿主销毁、按插槽提供界面。Pivot 可以先落实为每个后台任务有启动者与清理者、每个贡献有版本与回退显示、卸载后没有定时器和订阅残留。无需引入新的跨语言运行时。

**不能直接替换的三处。**

1. [DSH 命令](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/interaction/commands/src/index.ts) 的一次 execute 有自身命令身份，斜杠命令未必产生 Turn。Pivot Web 把不同 peer 都映射到同一会话。若让多个 DSH 会话直接写入，需验证 `_close_earlier_session_clarify` 是否跨会话取代旧问题。没有稳定映射前不接管主会话。
2. [jobs-local](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/jobs/jobs-local/README.md) 及 [agent-team](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/team/agent-team/README.md) 的本地机制不能作为已满足远程租约、跨进程接管和持久重放的证据。只允许 Pivot 创建任务、续租、门禁、判终和恢复，DSH 负责单次受限执行。
3. [headless 输出](https://github.com/deepseek-ai/deepseek-harness/blob/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/bundle/headless/src/json-stream.ts) 的 `projectJsonRun.finish` 发出 `type=final, reason.kind=completed` 等结构。[Pivot 通用 TOML 解析器](../pivot_worker/declarative.py) 认顶层 kind。隔离输入这种终帧，当前通用路径无合法回执，退出 0 进 terminal_failure / missing_final_receipt，非零且无回执进 transient_error。仅添加 TOML 配置不够。未跑 DSH 真机推理。

**最小可行性验收**　先固定 D 版本和一个只读样本，使用录制帧测试正常、取消、超时、畸形帧、重复终帧、终帧后非零退出和进程中断。只在语义终结、退出码与所需产物一致时由专用适配器发一次合法回执。CLI 成功文本不能直接充当任务验收。再在隔离 Mac 与 CVM 验证真实 hy4、子进程回收、会话目录隔离、费用、离线禁用及卸载。不能保证取消或无法证明终态就停止试验。撤掉适配器后原四类执行器、主 Web 和旧卡照常可用。

## 4. 先做两个能推翻方案的实验

### 4.1 第五执行器能否只改一次目录

**隔离实测 A 和 B 相同。** 固定 Node v24.24，截取两个提交自身的纯解析函数和测试夹具。复制一项只改 id 为 dsh，完全不安装 DSH。两种状态均输出 `4 4 rejected rejected rejected rejected`，依次对应原序、反序、追加、替换、缺失、重复。此为扩展兼容风险，不能据此报告线上四类执行器故障。

```bash
for ref in 52edb9b8e55831928509fb446be9de71f68c8dd5 d38a507401a84ee8a190cd08981b98a87e4d97da
do
{
  git show "$ref:frontend/src/features/settings/executorCatalog.ts"
  git show "$ref:frontend/src/features/settings/CloudSetup.tsx" | sed -n '10,53p;102,189p'
  git show "$ref:frontend/tests/executors-pane.test.ts" | sed -n '439,494p'
  cat <<'TS'
for (const fixture of [emptyCloudExecutorStatus, onlineCloudExecutorStatus]) {
  const x = fixture()
  const parse = executors => parseExecutorStatus({...x, executors})?.executors.length ?? 'rejected'
  const a = x.executors
  const more = [...a, {...a.at(-1), id:'dsh'}]
  console.log(x.state, parse(a), parse(a.toReversed()), parse(more),
    parse(more.filter(e => e.id !== 'cursor')), parse(a.slice(0,-1)),
    parse([...a.slice(0,-1),a[1]]))
}
TS
} | node --input-type=module-typescript
done
```

[CloudSetup.parseExecutorStatus](../frontend/src/features/settings/CloudSetup.tsx) 要求条目数、成员、状态、时间和计数一致。失败会清空整份状态。保留严格校验，明确每类数据的唯一来源。

|事实|生产点和消费点|目标|
|---|---|---|
|产品允许配置的执行器和档案键|[onboarding.KNOWN_CLASSES](../pivot_app/onboarding.py)、[executors._profile_payload](../pivot_app/api/executors.py)、[cloud_business._EXECUTOR_CLASSES](../pivot_app/cloud_business.py)、`turns.EXECUTOR_PROFILE_KEYS`|以现有类定义派生服务端目录，复用已有 known_classes，保留不同发布模式的可见性。只合并同义列表|
|本机真实可用能力|[discover_executors](../pivot_worker/executors.py)、探测和 Worker 标签|目录不替 Worker 作可用承诺。调度继续按平台、仓库 pin、权限、租约、容量和能力判定|
|界面可呈现的条目|[executorCatalog](../frontend/src/features/settings/executorCatalog.ts)、[workerReadiness](../frontend/src/features/settings/workerReadiness.ts)、CloudSetup|名称、图标和引导可本地化，资格不从图标表猜。未知类只读显示，无法确认时禁用动作，重复 ID、矛盾统计、过期响应仍拒绝|

**发布顺序**　先让新客户端理解带版本的可扩展响应，再由服务器按协商返回。未协商的旧客户端保持原四类契约及自洽统计。若第五类是唯一在线节点，原协议无法如实投影时明确报告不兼容并阻止启用，禁止伪造四类在线。新旧客户端 × 新旧服务端交叉测，禁用试验类即可回滚。验收要求添加只读模拟执行器无需改 Ledger、路由分支和 React 状态机。

**模型另测。** `resolve_worker_model` 区分显式请求、空串、缺省偏好、执行器档案和插件模型。`plugin_task_spec` 最终还有 `is_gateway_model_id(model) or MODELS[0]`，当前默认来自 coordinator。格式成立也可能不在实时目录。记录请求值、解析来源、最终 envelope、CLI 实际模型和用量，覆盖空值、下架、能力不匹配和网关超时。显式不可用模型需给出可见原因，不能悄悄改变成本。先查上游校验再判定是否存在实际降级。

### 4.2 任务越多还能否托管升级

**源码与隔离。** [attestation.inventory](../pivot_release_update/attestation.py) 在去重前读取历史 tasks 至 5001 条、jobs 至 10001 条，超过 5000 / 10000 直接拒绝，独立版本另限 64。用同一合法 name、sha、uri，给原函数注入两组查询结果，替代磁盘检查，结果如下。

|tasks / jobs|预期的版本数|隔离结果|
|---|---|---|
|5000 / 10000|1|返回一个 pin|
|5001 / 1|1|抛出历史清单不可确认|
|1 / 10001|1|同上|

在启用托管更新的配置下，[host](../pivot_release_update/host.py) → [control._assess](../pivot_release_update/control.py) → [discovery.inspect_plugins](../pivot_release_update/discovery.py) 会把无法证明的清单作为阻塞条件。影响范围是候选升级资格，运行中的任务不会因为这个上限直接停止。未实测主机升级。

**可行的减法**　在一致快照内投影所有 Job 引用，再纳入有归档字段或没有关联 Job 的 Task。先识别空值、缺字段、URI 冲突和同名多版本，再对完整三元组去重，保留独立版本与总字节上限。读取失败或遗漏证据仍阻断。不可只取最近 N 条、删历史、抬限额或依赖进程内缓存。大表仍有扫描成本，先比较执行计划。

[PluginRegistry.reload](../pivot_app/plugin/loader.py) 校验失败会跳过，后读取的同名条目覆盖先读者，内存归档沿用既有 `_by_sha`。重启时 `_restart_pin` 仍核对当前版本、实际磁盘和只读条件。即使查询修好，同名新旧版本也可能不可复原。复核 [release_web_update 测试](../tests/test_release_web_update.py) 中两个 restart_continuity 用例，再加冷启动、缺归档、坏 URI、无 Job 的旧任务、同名两版和 64/65 边界。先报告阻塞版本，不自动改写旧 pin。

## 5. 最值得先做的五个改动

以下为二审通过后的独立交付顺序。每项都应能独立撤回。先验证后改动，不要求一次完成整张表。

|优先级、目标|根因与最小变更|影响面、上线风险与回滚|自动化和观测|
|---|---|---|---|
|1 · 发布阻断，辨明四条新增失败|按 第 1 节拆 Daily 屏障，用真实 claim 和 SQL Gate 替代无效状态。仅当真库复现才修对应产品写点|测试侧低风险，修改持久化则高风险，分提交回退。保留未知操作和原始回执|同一 PostgreSQL 样本重复 100 次，按状态统计 409、实际执行次数、兄弟块丢失数和新失败集合|
|2 · P1，收紧生命周期和过期职责|`main._runtime` 的五个后台任务应在创建时登记清理，启动中断也要 cancel 并 await。`Ledger.expire` 分离租约处理，沿用原事务和提交后通知|服务退出和恢复，中风险。回退代码，无数据迁移。避免某个 close 失败跳过其他清理|逐个启动点抛错、正常关停、关停中断、过期与回执并发。残留任务 0，变化卡通知不丢，G6 两项消除|
|3 · 发布阻断，正式安装与能力矩阵|`install/pivot.py`、`deploy/production.py`、`deploy/cloud_web.py` 共用发布身份、预检、槽位切换、健康检查和回滚步骤，只把 OS 服务管理与路径留在平台侧|发布面高风险。先在隔离机切回上一槽位，迁移不兼容时先演练数据恢复。禁止在生产试错|见 第 8 节，双平台全新安装、升级、失败回滚、冷重启。记录构建来源、健康耗时、回滚时间和数据比对|
|4 · P1，收敛执行器目录|按 第 4.1 节删除重复后端常量和前端资格猜测，先做读者兼容。禁止同时迁移模型路由|设置、入网、模型分派，中风险。撤掉新增目录条目，保留原协议|新旧互测、第五类、未知类、过期状态、离线 Worker，原四类行为差异 0，记录解析拒绝原因和错误派发数|
|5 · P1，消除历史总量升级门槛|按 第 4.2 节改清单查询，校验与磁盘复原条件不变。已接近阈值的部署提前做|仅托管更新检查，中高风险。回滚原查询并维持受阻状态，禁止无证明升级|阈值前后去重结果相同，坏引用误放行 0，记录行数、版本数、查询时间和阻断原因|

## 6. 如何让后续开发持续做减法

[AGENTS.md](../AGENTS.md) 要求同一职责只留一条生效路径。禁止提前复制一个 v2 内核。以下各项先用固定输入记录现有输出，再在同一次合入中接管和删除旧实现。只有外部协议需要版本协商，内部判定只留一个生产点。

|删除或合并对象|替代边界与能减少的复杂度|不减功能的证明|
|---|---|---|
|执行器同义常量及一对一映射|第 4.1 节，至少三处服务端清单对齐为一次定义，前端只维护展示元数据|四类入网、模型选择、离线和旧客户端回放，新增模拟类不修改已有任务逻辑|
|`main._runtime` 分散维护的创建、取消与 gather 清单|五个任务共用一次登记和反向清理。无需动态生命周期框架|启动一半失败、监听失败、重复启动关停，清理完成后连接与后台任务回到基线|
|业务验收文案在 Ledger 多处传播|[release_assessment](../pivot_ledger/release_assessment.py) 被 guard、coordination、delivery、presentation、requirements 引用。先把报告解释收口为固定输入输出的纯规则，删除下游重复文案分支。Ledger 保持状态与门禁裁决权|[规则样本](../tests/test_release_assessment.py) 与 [交付测试](../tests/test_delivery_control.py) 做新旧判定对照，否定句、冲突结论、缺证据、历史记录均应相同。禁止让外部插件写状态|
|[工作发送](../frontend/src/features/mission/useChatOutbox.tsx) 与 [Daily 待发](../frontend/src/plugins/daily/pendingSends.ts) 中等价的重发判定|先对照确认键、请求内容冻结和超时规则，仅抽出相同的纯重试判定。保留独立会话、存储键和模式|模拟已提交但 ACK 丢失、刷新、切会话、换附件。若等价性不成立，保留差异并仅共享契约用例|
|Orca 上游依赖范围|从 [OrcaRows](../frontend/src/features/mission/OrcaRows.tsx)、[orcaToolRunSentence](../frontend/src/features/mission/orcaToolRunSentence.ts)、[对应测试](../frontend/tests/dialog-thinking-frontend.test.ts) 的四条导入边开始，收窄思考摘要、时长与工具句子所需模块。保留 OrcaChatHost、卡片和审批界面|`cd frontend && npm run --silent vendor:graph`，重新检查类型、动态导入、构建、许可证、中文与英文浏览器快照。仅删证明不可达的文件|
|未受约束的新增跨包依赖|`check_shape.py` 的 ALLOWED_IMPORTS 未列 pivot_cloud 和 pivot_release_update，未知包告警不能替代内部导入检查。为现有两包补方向测试，删掉靠冻结未知包告警维持的盲区|对每包反向依赖做负例，校验 [test_layer_boundaries](../tests/test_layer_boundaries.py)。表数限制与 AGENTS 的迁移要求分开处理，先证明新旧 schema 兼容|

**体量估计的边界**　A 的静态盘点中前端非 vendor TS/TSX 约 198 文件、27958 行，vendor 约 854 文件、85465 行。用非 vendor 源码与测试作根，正则跟踪相对路径、别名和类型引用，模拟切掉上述四条边，约 812 文件、81897 行失去可达性。此数字仅用于排查顺序，不能折算为可删行数、包体或运行提速。需处理非字面量导入、CSS、构建入口和类型导出后重算。只要有一项关键界面缺失就撤回该批删除。

**新增功能放在哪里**　新业务优先使用已有 `pivot.plugin/v1` 的输入、输出、执行要求和 followups。插件目录禁放 Python。新增展示优先用 [registry](../frontend/src/registry) 内的 plugins、renderers、contributions 与通用降级。新执行器实现 Worker adapter 和探测。只有改变并发、幂等、恢复或权限不变量才触及 Ledger。每次评审列出新增能力必须修改的现有模块、被删除的重复判断、旧卡读回结果及禁用该能力后的行为。

## 7. 故障验收与五条性能基线

表格是二审实验设计。现有测试是起点，不代表整个场景已通过。每个场景保存版本、随机种子、注入时刻、独立连接读到的状态、实际调用计数和用户最终看到的内容。用屏障或可控时钟，避免用 sleep 猜事务顺序。

|场景|当前依据和缺口|正确行为与判失败条件|
|---|---|---|
|01 相同消息并发两次，第三次改正文或附件|messages._existing 和数据库唯一键，需真并发|同请求一个 Turn，异参冲突，重发不多建任务|
|02 消息提交后、schedule 前进程退出|runner.recover 与 [租约恢复测试](../tests/test_turn_lease_recovery.py)|重启后完成或给明确失败。不存在永久 pending 或两个有效 owner|
|03 租约到期后新 owner 完成，旧 owner 迟交|owner_matches 和终态去重|原终态不变，不能追加第二条回复或副作用|
|04 用户停止与提交同时发生|[停止重放测试](../tests/test_turn_stop_replay.py)，另有任务取消 API|停止先提交则不派发，派发先提交则显示已有任务，用户可独立取消，子进程最终退出|
|05 双 Worker 抢最后一格，旧心跳和完成迟到|[test_ledger](../tests/test_ledger.py)、[租约检查](../tests/test_job_lease_current.py)|总容量不超限，旧事件不续租、不改变新结果。精确到期边界独立测|
|06 外部成功、Worker 重启、回执发送丢失|[回执修复测试](../tests/test_receipt_repair.py)，本地文件有时限|同一事件重放，实际执行计数为 1。不能确认时进入核对，跨 300 秒再测，不得自动新派单|
|07 审批期间取消、替换作业、参数变化或过期|guard、tasks.resolve_gate_in_tx 路径及 test_ledger 的并发门禁用例|同一决定重放一致，异参及旧授权不适用于新作业。用计数型执行器证明未误启动|
|08 模型超时、格式错、反复派同一计划|runner、coordinator 的局部轮数上限|记录每次重试来源、总用量和计划摘要。必须有可解释终止、可停止、无重复制卡|
|09 SSE 重复、乱序、跨 epoch，快照后到|隔离向 EventBus 发 501 条，游标 0 或旧 epoch 触发 resync_required，游标 500 收最后一条与 heartbeat|重连后按持久 ID 合并，完成消息不被 partial 覆盖，不丢窗口外分页，不出现两份最终回复|
|10 续作混合新任务、同文字不同任务|routing.same_card，旧卡另有分支|保留原任务 ID、仓库 pin 和附件归属。并行合法任务不能因标题相似被折叠|
|11 看门狗检测重复输出或长时间无输出|[watchdog](../pivot_worker/watchdog.py)、probes.apply 和 test_probe_fuse|分别模拟有效长任务、真实循环和旧 probe，记录误报、纠偏次数、是否进入人工门禁，禁止无限自重启|
|12 Daily 执行中、完成后、完成写回前中断|第 1.1 节的两个不同时间线|执行一次、兄弟块保留、成功可重放，结果未知时不可再次执行|
|13 第五执行器和旧版客户端共存|第 4.1 节已证明严格解析会拒绝新集合|原四类可用，不把未知能力标在线可派发，不将一项错误解释为所有节点离线|
|14 历史任务增长、插件变版、冷启动升级|第 4.2 节只隔离验证数量限制|同一有效引用不受总行数阻塞，坏引用可定位且阻止升级，历史作业可读取原版本|
|15 Mac 与 CVM 同版本、不同运行模式|第 8 节，实机待证|两端符合已批准的能力表和回滚标准，禁用项在 UI、API、实际副作用三处一致|

### 性能优先级

仅第一项有 Q 提供的延迟参考。其余均为假设和建议验收值，不能作为现有 SLA。相同机型、PG 版本、种子与并发，先预热，至少三批独立采样，报告样本数、吞吐、P50/P95/P99、错误率和最老排队时间。尾延迟样本不足时只报原始分布。

|热点|如何定位成本|建议放行条件与反作用|
|---|---|---|
|claim_job 全局事务锁和候选排序|用 Q 的 [claim_probe](https://github.com/Frankly666/pivot/blob/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5/tests/qa_kernel/claim_probe.py)、[sql_profile](https://github.com/Frankly666/pivot/blob/a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5/tests/qa_kernel/sql_profile.py) 分解锁等待、候选查询和整笔事务。Q 报大样本查询约 867–870 ms，15.4 秒 P99 混入串行等待|先复现再优化索引与过滤，候选 P95 下降至少 30%，容量超限 0，低优先级最长等待不恶化。不可先删锁|
|快照、重连、分页|按 1、20、100 个客户端记录 SQL 条数、响应字节、首次可交互和 React 提交次数|正常消息增量不触发全量重载，同数据重连 P95 不恶化，重复终态 0|
|计划上下文和模型重试|固定 10、100、1000 条历史，分别记录 views.project、拼装时间、输入 token 和每任务模型调用|历史增长后输入仍受预算约束，原卡、最新证据、未决审批召回全部保持。先测再决定是否压缩|
|后台 expire / recover|15 秒周期，分开测空闲、积压和大量同时过期时的锁时长、批量读写及通知量|一轮 P95 小于周期，过期恢复最终收敛，不重复触发，不以延长扫描周期掩盖积压|
|更新清单与冷启动|固定 1 个及 64 个版本，扩任务至阈值上下和 10 万行，比较数据库扫描、传输行数、进程峰值和磁盘摘要时间|传回应用的数据量随不同引用增长，错误放行 0，内存不随重复历史线性放大。全表扫描另报|

## 8. 正式安装、二审命令与接手节奏

### 最容易误判的产品边界

[安装器 check_platform](../install/pivot.py) 明确限定 Linux x86_64。此入口不能证明 Darwin arm64 正式可装。Mac 上打开浏览器、启动开发服务器或跑 Worker 都不算 Mac 整套安装通过。Q 的 `./pivot release --check --local` 遇到 existing_data_without_live_slot，空目录得到 initial_install_required。保留对已有数据的保护，分别复现干净首装、构建污染目录和已有正式槽位，不能用前两者代替升级验收。

CVM 是机器，[cloud_web](../deploy/cloud_web.py) 的 cloud / intranet-http 是应用模式。[浏览器路由](../pivot_cloud/routes.py) 允许 messages、stream、cancel、priority 等，没有普通 followup、actions 或 gates/resolve 的全套入口。`turns.make_plan(cloud=True)` 对普通 Worker 派发返回配置失败且没有任务效果，参见 [云端业务测试](../tests/cloud_business/test_business.py) 的 `test_verified_route_one_shot_and_turn_without_worker`。受限文本审阅单独测。若产品要求 CVM 上完整远程工作台，此项是功能缺口。若 CVM 使用另一正式运行配置，必须证明实际生效配置，不能把 cloud 限制套到所有服务器，也不能为求一致直接放开整段 API。

|验收阶段|Mac 本地正式安装和隔离 CVM 都要提交的证据|
|---|---|
|干净首装|OS、架构、运行模式、同一源码提交、各平台包摘要、服务启动日志、Web 与 Worker 版本、数据库迁移版本。禁止手补文件或开发服务器代替|
|真实工作流|发送与续作、附件、审批、取消、模型选择、Worker 重连、插件产物、日程、重启恢复。按产品批准的能力矩阵逐项列出可用或明确禁用，至少一次真实 hy4 只读任务|
|旧版升级|准备脱敏旧数据、未决 Gate、进行中作业和旧插件引用。按同一发布入口预检、切换、健康确认，比较 ID、状态、可读性和执行次数|
|失败回滚|在隔离环境制造候选启动失败，证明旧槽位可启动、旧卡可读、未重复执行。涉及不可逆数据变更必须另验备份恢复，不能只回切二进制|

### 二审执行顺序

先读 [README](../README.md)、[AGENTS](../AGENTS.md)、[卡片动作](adr-0004-card-actions.md)、[Worker](adr-0005-worker-system.md) 和 [日程](adr-0006-schedules.md)。在隔离环境按 A、B、Q 分批运行，独立数据库、端口、浏览器存储和构建输出。每批核对 `git rev-parse HEAD HEAD^{tree}` 以及实际提供页面的进程。避免 Q 的测试文件改变 B 的 shape、发现集合和统计。

以下命令逐条运行并分别保存退出码。本轮直接执行 `tests/test_layer_boundaries.py` 内两个函数均通过，范围只含文件中指定的导入和调用边界。先按仓库依赖准备 Python、Node、PostgreSQL 和浏览器。Q 报告需在测试环境补装项目声明的 updater extra，否则可能缺 cryptography。浏览器要有构建产物和可用 Chromium。跳过、安装失败、模型不可达都应单列。

```bash
# A、B 各自执行，记录完整收集清单和结果
./pivot doctor
./pivot test backend --collect-only -q
./pivot test backend
./pivot test shape --json
./pivot check
(cd frontend && npm run build)
./pivot test browser
./pivot test all

# B 单独定位差异，分别保留栈和复现次数
./pivot test backend tests/test_daily_config.py::test_daily_proposal_claim_is_durable_and_preserves_siblings -vv
./pivot test backend tests/test_pinned_coding.py -k 'formal_clarify_keeps_original_coding_pin or clarify_decision_replay_is_for_the_requested_gate_only' -vv
./pivot test backend tests/test_scopes.py::test_probe_fuse -vv
./pivot test backend tests/test_job_lease_current.py tests/test_turn_lease_recovery.py tests/test_turn_stop_replay.py tests/test_receipt_repair.py -q

# Q 单独执行，先查独立回归是否纳入套件
./pivot test backend tests/qa_kernel --collect-only -q
./pivot test backend tests/qa_kernel/test_qa_regressions.py -vv
./pivot test backend tests/qa_kernel -q
```

**首轮交付为二审结论。** 每项输出「结论 ID、支持或反驳、提交与环境、最小反例、实际与预期、缺失证据、优先级、最小差异、验证与回滚」。原始输出脱敏保存在可取回的证据位置，在报告里给索引和摘要。先确认四条新增失败、安装能力和状态一致性，再决定改哪些文件。不要把本文的排序当成已获验证的缺陷单。

|阶段|交付与退出条件|
|---|---|
|上线前|复核四项、恢复 shape、解释并处理历史失败、补实机与外部副作用证据。产品要求的正式能力任一未验，保留 NO-GO 或 BLOCKED。先交可单独回退的小修复|
|上线后两周内|执行器目录兼容、清单增长边界、守护任务清理、业务规则收口，按真实负载选择一条热点优化。已达到更新上限或影响本次部署的工作前移|
|证据达标后再做|Orca 依赖减量、可选 DSH headless 小试、跨进程事件扩展。现有能力不丢失且第二个同类扩展无需再改内核，才推广该做法|

**只有三个外部决策会改变路线。** 一是 CVM 必须具备完整 Worker 与审批，还是允许受限模式。二是首发 Mac 的 CPU 架构和现有安装数据是否必须就地升级。三是外部操作已发生但回执丢失时，哪些业务凭证足以让谁确认完成。查不到结论就保留限制，不猜测实际授权或清空历史。

**Gemini Carbon 后续开发约定**　从核验过的产品提交开短分支，Q 与本文只作证据。每批只改一个责任边界，保留功能回归清单、撤回路径和可复现数据。每轮结束即使尚未通过也将有价值的变更推到独立远程分支，标明失败项和未完成状态。回读远程 SHA、父提交和文件差异后才报告已推送。不要覆盖原分支、把红灯当作放行、提交运行日志或未经授权部署。

## 附录 · 无数据库的最小反证

在已核验的 B 仓库根目录运行，用 Python 3.12 标准库读取原函数。此片段只检验分支和阈值。内存替身不模拟 SQL、进程崩溃、磁盘和主机，不能用于上线签字。执行结果依次应为完成前 409、完成后相等且只执行一次、清单 1 个版本、两次历史总量拒绝。若函数形态已变，先恢复固定版本的实验环境。

```bash
python3 -B - <<'PY'
import ast,uuid,threading,datetime
from concurrent.futures import ThreadPoolExecutor
def extract(path, names):
 tree=ast.parse(open(path).read())
 tree.body=[n for n in tree.body if getattr(n,'name','') in names]
 exec(compile(tree,path,'exec'),globals())
execute_proposal=None
extract('pivot_ledger/types.py',{'LedgerError'})
extract('pivot_app/daily_config.py',{'_check_pending','_apply_once'})
utcnow=lambda:datetime.datetime.now(datetime.timezone.utc)
blocks={'a':dict(id='a',action='setup_local_worker',status='pending',sha256='test',summary='原提议')}
entered,release=threading.Event(),threading.Event()
calls=[]
def _write_proposal(ledger,bus,sid,pid,fn):
 if fn.__name__=='finish':
  entered.set()
  assert release.wait(5)
 blocks[pid]=fn(None,dict(blocks[pid]))
 return blocks[pid]
def execute(ctx,block):
 calls.append(block['id'])
 return "已接入"
def apply():
 return _apply_once({'bus':None,'ledger':None},'daily:1','a',execute=execute)
with ThreadPoolExecutor(1) as pool:
 future=pool.submit(apply)
 assert entered.wait(5)
 try: apply()
 except LedgerError as e: print('before finish',e.status,e.code)
 finally: release.set()
 result=future.result()
 print('after finish',result['status'],apply()==result,calls)
import re
from types import SimpleNamespace as Bag
from contextlib import nullcontext
class UpdateError(Exception):
    pass
extract('pivot_release_update/attestation.py', {'inventory'})
MAX_TOTAL_BYTES = 1000
_restart_pin = lambda *args: 1
plugins = Bag(release_compatibility_inventory=lambda: ())
pin = ('demo', 'a'*64, '/api/v1/worker/plugins/demo/' + 'a'*64 + '.tar')
text = str
for nt, nj in [(5000,10000),(5001,1),(1,10001)]:
    def query(sql):
        tasks = 'FROM tasks' in sql
        rows = [(i if tasks else 0, *pin) for i in range(nt if tasks else nj)]
        return Bag(all=lambda: rows)
    ledger = Bag(readonly=lambda: nullcontext(Bag(execute=query)))
    try:
        print(nt, nj, len(inventory(ledger,plugins)['pins']))
    except UpdateError as exc:
        print(nt, nj, str(exc))
PY
```
