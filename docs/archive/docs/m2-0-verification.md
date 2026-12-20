# M2-0 ·「卡片动作协议 + 类型化契约」验证文档

- 卡号：`m2-0`，分支 `wip/m2-0`，工作树 `/data/workspace/TencentProject/pivot2-wt/m2-0`
- 起始 commit：`3799eaf`（`merge: M1-C one-sentence dispatch (wip/m1-route)`）。开工时主树已出现该提交，按正常路径 `scripts/wt.sh new m2-0`，未走超时兜底。
- 门禁：树内 `bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0`
- ADR：`docs/adr-0004-card-actions.md`（Proposed）
- 未调真模型；未碰 8441 / 8421 / nginx / Magpie 配置；未 push、未合并。

## 1. 改动清单（全部在白名单内）

| 文件 | 改动 |
| --- | --- |
| `pivot_app/actions.py` | 新增：纯函数 `derive_actions` / `render_goal`、`TaskCard` / `ActionView` / `ActionInput` / `ActionReq` / `ActionResult` / `GateResolutionCard`、唯一出口 `publish_task` 与 `ActionProjector`、通用入口执行 `run_action` |
| `pivot_app/api/user.py` | 全部路由补 `response_model`；新增 `POST /tasks/{task_id}/actions/{action_id}`；`priority` / `followup` 补 session 归属校验；7 处 `publish("task")` 改走 projector；会话参数收敛为 `Depends(derive_session_id)` |
| `pivot_app/api/worker.py` | claim / events 的任务推送改走 projector（`events` 仍另推未决 `gate`，SSE 种类不变） |
| `pivot_app/turns.py` | 回合提交的任务推送改走 `publish_task`，并带上该任务刚开的门禁 |
| `pivot_app/plugin/loader.py` | `PluginFollowupSpec` 新增 `goal` / `on`（`on` 默认 `["done"]`，类型为 `TaskState`）；顶层属性上限 12 → 13；`list_views` 直接输出 manifest |
| `plugins/research/plugin.yaml` | 新增 1 个 followup：done 后「据此再深挖」→ research |
| `docs/adr-0004-card-actions.md`、`docs/m2-0-verification.md`、`docs/contracts/openapi.json` | 新增 |
| `tests/test_m20_actions.py`、`tests/test_m20_contract.py` | 新增 22 + 3 组 |

未改：`pivot_ledger/`（只复用）、`frontend/`、`scripts/*`、既有测试、集成者文件；未加表、任务折叠字段、SSE 种类、环境变量。

## 2. 动作示例（`waiting` 任务 + 未决 `review` 门禁 + 1 个产物）

```json
[
  {"id": "cancel", "kind": "command", "label": "中断", "tone": "danger",
   "confirm": "确定中断这个任务？已产生的中间结果不会保留。"},
  {"id": "gate:gat_1:accept", "kind": "command", "label": "采纳", "tone": "primary"},
  {"id": "gate:gat_1:rework", "kind": "command", "label": "返工", "tone": "default",
   "input": {"placeholder": "说明要改什么", "required": true}},
  {"id": "link:abababababab", "kind": "link", "label": "报告", "tone": "default",
   "href": "/api/v1/user/artifacts/ababababababababababababababababababababababababababababababababab"}
]
```

## 3. 验证

| 项 | 结果 |
| --- | --- |
| `tests/test_m20_actions.py` | 22 组全绿 |
| `tests/test_m20_contract.py` | 3 组全绿；连续 3 次全量运行稳定 |
| 契约漂移 | 故意改快照里的 `tone.enum` → `test_case01` 变红；恢复后变绿 |
| 单元全套 | `173 passed, 1 skipped`（含既有全部测试，旧接口行为未变） |
| `bash scripts/done.sh` | `DONE 8/8`（unit / shape / budget / accept 10/10 / layer / touch 6 / frontend / writes） |
| `scripts/check_shape.py` | 0 violations；`pivot_app` 1999 行（预算 2000） |

## 4. 自主决策（岔路）

1. **`command_id` 全局唯一**：账本按动作种类分 scope 存幂等（`cancel_task` / `resolve_gate` / `create_task`），同一个 `command_id` 换动作或换任务在账本层不会冲突。入口层加一次全局判定，冲突返回 `409`「该 command_id 已用于其它动作。」，不执行。
2. **`followup:<序号>` 的序号**是任务插件 manifest `followups` 列表下标（从 0 起）。执行时重新从 manifest 取 spec 并校验目标插件存在，否则 409。
3. **followup 建出的子任务 `title` 取 `label`**，`goal` 为渲染后的模板；卡片 `goal` 是折叠后的标题，完整 goal 在 Job 信封里。
4. **回合提交的任务推送**在内存里拿不到账本会话，走 `publish_task` 时传入该任务刚开的门禁；`plugins=None` 时 followup 不出现（`derive_actions` 的纯函数形态）。
5. **`plugin.yaml` 顶层属性上限 12 → 13**：`followups` 原本就是白名单外的第 13 个键，不放宽则示例 manifest 直接加载失败。
6. **`plugin.yaml` 的 `on` 必须加引号**：YAML 1.1 会把裸键 `on` 解析成布尔 `True`，示例 manifest 一度因此被拒载、research 插件整体不可用。manifest 里写作 `"on"`。
7. **渠道代理的 `operationId`**：多方法路由在 FastAPI 里取自无序方法集合，跨进程会变；快照按方法固定为 `proxy_channel_<method>`，其余字段逐字比对。
8. **二进制 / 流式响应**（产物、附件预览、SSE、渠道代理）用 `response_class` + `responses` 显式声明，契约里不再有「无类型 200」。
9. **`TaskCard.artifacts` 用 `ArtifactItem`**（`extra="forbid"`）替代 `dict`，使产物结构进入契约。
10. **产物 `link` 动作**不按 id 匹配产物，收到 `link:` 一律 422。

## 5. 需决策（只写不做）

1. **`followup` 的权限档与 `requires` 取目标插件 manifest**；若目标插件是 `external`，账本照旧先挂审批门禁。是否需要「跟随原任务权限档」由用户定。
2. **`goal` 模板只支持 `{goal}` / `{result}`**；`{result}` 取 `latest_result`（80 字折叠），深挖时拿不到完整结论。要不要把完整结论放进 followup 的 Job 信封（`upstream` 已有上游摘要与产物）需另开卡。
3. **`pivot_app` 预算 1999 / 2000**，只余 1 行。后续任何 `pivot_app` 改动都会立刻触顶；建议把 `pivot_app/api/user.py` 的 DTO 壳移到独立模块，或由用户决定是否上调预算。本卡未改预算。
4. **`/api/v1/user/channels/{name}/{subpath}` 是透传代理**，其 200 响应体是上游任意内容，契约只能声明为二进制流；是否给它单独的类型化契约需另议。

## 6. 提交

本分支 `wip/m2-0` 的 HEAD（hash 以 `git log -1` 为准；文档内不写 hash，避免 amend 后失真）。未合并、未 push。
