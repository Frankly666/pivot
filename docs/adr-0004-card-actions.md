# ADR-0004 · 卡片动作协议 v1 与类型化契约

| 状态 | Accepted |
| --- | --- |
| 日期 | 2026-12-05 |
| 批准人 | 用户授权 M2-I2 集成者卡合并（2026-12-05）；由 merge `73cf535` 生效；验收见 `docs/m2-i2-verification.md` |
| 范围 | `pivot_app/actions.py`（新增）、`pivot_app/api/user.py`、`pivot_app/api/worker.py`、`pivot_app/turns.py`、`pivot_app/plugin/loader.py`、`plugins/research/plugin.yaml` 的 `followups` 段、`docs/contracts/openapi.json`（新增）、`tests/test_m20_*.py`（新增） |
| 关联 | ADR-0002（Composer 与持久回合）、ADR-0003（内核硬化）、`docs/m2-0-verification.md` |

## 背景

前端要可换壳，卡片后续会加跳转、快速批阅和各种按钮。现状三处缺口：

1. 按钮逻辑写死在 `frontend/src/features/**/MissionCard.tsx`；后端不告诉 UI「这张卡现在能做什么」。
2. `plugin.yaml` 的 `followups` 字段早已定义，但服务端没有任何代码消费它。
3. `/api/v1/user/*` 多数路由没有 `response_model`，运行时 `openapi.json` 不能当契约，也无法发现漂移。

目标：后端给出每张卡的可用动作、一个通用入口执行、契约可机读。**不加表、不加任务折叠字段、不加 SSE 种类、不加环境变量。**

## 决策

### 1. 动作元素（协议 v1）

任务视图新增计算字段 `actions[]`，元素：

```json
{"id": "gate:gat_x:rework", "kind": "command", "label": "返工", "tone": "default",
 "input": {"placeholder": "说明要改什么", "required": true}}
```

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `id` | 字符串 | 动作标识，执行时原样回传 |
| `kind` | `link` / `command` / `followup` | 只有三种 |
| `label` | 字符串 | 按钮文案 |
| `tone` | `primary` / `default` / `danger` | 视觉权重 |
| `input` | `{placeholder, required}`，可缺省 | 需要用户输入时出现 |
| `confirm` | 二次确认文案，可缺省 | |
| `href` | 相对 API 根的路径，可缺省 | 仅 `link`；由前端拼前缀 |

- **不落库**：按任务状态与未决门禁实时算，任何缓存都不持有它。
- 值为 `null` 的可选字段在输出中省略（`input?` / `confirm?` / `href?`）。

### 2. 动作来源（顺序固定）

| 顺序 | 条件 | 动作 |
| --- | --- | --- |
| 1 | 任务未终态（`queued` / `working` / `waiting`） | `cancel`：kind `command`，label「中断」，tone `danger`，带 `confirm` |
| 2 | 该任务有未决门禁（`state == "open"`） | `approval` → `gate:<gate_id>:approve`（primary）/ `gate:<gate_id>:reject`（danger）；`review` → `gate:<gate_id>:accept`（primary）/ `gate:<gate_id>:rework`（`input.required`）；`clarify` → `gate:<gate_id>:answer`（`input.required`） |
| 3 | 任务插件 manifest 的 `followups[i]` 命中当前状态 | `followup:<i>`（`i` 为 manifest 列表下标，从 0 起） |
| 4 | 每个产物 | `link:<sha256 前 12 位>`，`href=/api/v1/user/artifacts/<sha256>` |

- 只有 `state == "open"` 的门禁产生动作；已解决 / 已取消 / 已过期的门禁不产生。
- `gate:<gate_id>:<decision>` 里的 `decision` 只取门禁种类允许的取值（与 `resolve_gate_in_tx` 的 `allowed_map` 一致），执行端不重新发明枚举。
- 产物 `link` 的 `id` 只用 sha256 前 12 位做展示与定位；执行端收到 `link:` 动作一律 422，不按 id 匹配产物。

### 3. 插件 followups 扩展

`PluginFollowupSpec` 在 `label`、`plugin` 之外新增：

| 字段 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `goal` | 字符串 | 缺省时回落到 `label` | 模板，**只支持** `{goal}` 与 `{result}` 两个占位符 |
| `on` | 状态列表 | `["done"]` | 触发状态，取值限于六个任务状态 |

- `{goal}` → 本任务 `goal`；`{result}` → 本任务 `latest_result`（为空时替换为空串）。
- 模板里其它 `{...}` 形态按字面保留，不做格式化，不报错。
- 示例（`plugins/research/plugin.yaml`）：`done` 后「据此再深挖」→ `research`。

### 4. 唯一出口

纯函数 `pivot_app/actions.py::derive_actions(task, open_gates, plugins)`。

所有对外输出任务的地方——`GET /tasks`、`GET /tasks/{id}`、`GET /snapshot`、全部 SSE `task` 事件——都经同一个出口附加 `actions`：

- 新增 `TaskCard = TaskView + actions[]`（`pivot_app/actions.py`）与 `ActionProjector`；
- 现有 7 处 `bus.publish("task", ...)` 收拢为 `publish_task(bus, task, open_gates, channel)` 一个出口，路由层不再直接拼装任务事件；
- 回合提交（`turns.publish_turn`）在内存里拿不到账本会话，传入该任务刚开的门禁；其余出口一律按任务 ID 从账本重读最新行再算 `actions`；
- 门禁事件照旧单独发 `gate`（SSE 种类不变），卡片上的 `actions` 已包含这些未决门禁。

### 5. 通用执行入口

`POST /api/v1/user/tasks/{task_id}/actions/{action_id}`，body `{command_id, text?}`。

处理顺序（任一步失败即返回，不产生副作用）：

1. 按 session 校验任务归属；不存在或不属于该 session → `404`。
2. 服务端重算该任务的 `actions`；`action_id` 不在其中 → `409`，文案「按钮已过期，请刷新」。
3. `kind == "link"` → `422`（前端自己打开）。
4. `input.required` 且缺 `text`（或只有空白）→ `422`。
5. 执行：
   - `cancel` → `ledger.cancel_task(command_id, task_id, "user", session_id)`；
   - `gate:<gate_id>:<decision>` → `ledger.resolve_gate(command_id, gate_id, "user", decision, text, session_id)`；
   - `followup:<i>` → 用渲染后的 `goal` 调 `ledger.create_task(command_id, TaskSpec(..., after_task=task_id))`，权限档与 `requires` 取目标插件 manifest，审批门禁照旧由账本开。
6. 成功后照常推 SSE（`task` / `gate`），返回 `{task, created_task?}`：`task` 是本任务最新卡片（带重新算出的 `actions`），`created_task` 仅 followup 时出现。

幂等：`command_id` 作幂等键，重放返回第一次的结果，不重复执行。账本按动作种类分 scope 存幂等，所以入口层再按「全局唯一」判一次：同一个 `command_id` 换动作或换任务 → `409`「该 command_id 已用于其它动作。」

### 6. 兼容与顺手加固

- 旧接口 `POST /tasks/{id}/cancel`、`POST /gates/{id}/resolve`、`POST /tasks/{id}/followup` 保留，行为不变。
- `POST /tasks/{id}/priority` 与 `POST /tasks/{id}/followup` 补 session 归属校验：任务不属于该 session → `404`。
- `priority` 的 session 校验在应用层完成（`pivot_ledger` 不改）。

### 7. 明确不做

按钮位置 / 图标 / 布局；批量接口（快速批阅由前端循环调用）；按钮级权限；外部 http 链接（等第一个插件需要时再开）。

## 契约

- `/api/v1/user/*` 全部路由补 `response_model`，优先复用 `pivot_ledger` 现有 View 模型（`TaskView` / `GateView` / `MessageView` / `GateResolution` / `ArtifactRef`）；新增的只有 `ActionView` / `ActionInput` / `TaskCard` 及少量请求 / 响应壳。
- 新增 `docs/contracts/openapi.json`：运行时 `app.openapi()` 的规范化快照（只含 `/api/v1/user/*` 路径及其可达 schema，按 key 排序）。渠道代理是多方法路由，FastAPI 给它的 `operationId` 取自无序方法集合、跨进程会变，快照里按方法固定为 `proxy_channel_<method>`。
- 二进制与流式响应（产物、附件预览、SSE、渠道代理）用 `response_class` + `responses` 显式声明，契约里不再有「无类型 200」。
- 新增 `tests/test_m20_contract.py`：断言运行时 OpenAPI 与该文件一致，契约漂移即红。
- 响应模型会过滤多余字段并校验类型；本轮核对过既有测试与前端 `transport.ts`，未依赖被过滤的字段。

## 新增概念

仅新增 `ActionView` / `ActionInput` / `TaskCard` / `ActionReq` / `ActionResult` / `GateResolutionCard` 等 DTO、`PluginFollowupSpec.goal` / `.on` 两个 manifest 字段、一个用户 API 路由。`plugin.yaml` 顶层属性上限由 12 放宽到 13（`followups`）。无新表、无新任务状态、无新门禁种类、无新 SSE 种类、无新环境变量。

## 删除概念

删除「按钮逻辑只存在于前端」「`followups` 字段无人消费」「任务事件在 7 处各自拼装」「`/api/v1/user/*` 响应无类型」。

## 行数与回退

本卡自身未提高 `shape_budget.json`；实测行数见 `docs/m2-0-verification.md`。**M2-I2 集成时由用户裁决把 `pivot_app` 上限 2000 → 2500**（提交 `15a7205`，理由：动作协议与后续执行机接口都落在 `pivot_app`；`core_total` 8000 不变），合并后实测 `pivot_app` 2017 行。回退：撤掉 `pivot_app/actions.py`、上述四个文件的改动、`plugins/research/plugin.yaml` 的 `followups` 段与三份新增文件即可；账本与旧接口不受影响。
