# Router 离线评测与加固验证（V 阶段前置）

日期：2026-12-04 · 仓库：`/data/workspace/TencentProject/pivot2`（`main`）
**未调用任何真实模型、未启动真 Worker、未触碰旧仓 `pivot`、未提交未推送。**

## 1. 门禁结果

```
bash scripts/done.sh
PASS unit / shape / budget / accept (10/10, 隔离随机端口) / layer / touch (6) / frontend / writes
DONE 8/8      shape violations: 0
```
日志：`.artifacts/router-eval/done.log`

## 2. 评测用例（`tests/test_router_eval.py`，21 组，纯离线确定性）

| # | 用例 | 结果 |
| --- | --- | --- |
| 01 | 直答 `answer` | PASS |
| 02 | 单派单 `dispatch`（默认 `priority=2`） | PASS |
| 03 | 回复并多派单 `answer.dispatches`（3 条，priority 1/2/3） | PASS |
| 04 | `continue_task` 续作 | PASS |
| 05 | `after_task` 依赖前置 | PASS |
| 06 | 澄清 `clarify` | PASS |
| 07 | 查询 `lookup`（`query` / `task_id`） | PASS |
| 08 | 记忆与删除 `remember`（`value=null`） | PASS |
| 09 | `external` 门禁提醒（`make_plan` 回复含「批准」） | PASS |
| 10 | 顶层非法插件拦截 | PASS |
| 11 | 嵌套 `dispatches` 非法插件拦截（去重排序） | PASS |
| 12 | JSON 前后夹杂说明文字 | PASS |
| 13 | ```json 代码围栏 | PASS |
| 14 | 多余花括号 / 前置诱饵 `{见下}` / 诱饵 JSON 对象 | PASS |
| 15 | 畸形 JSON、截断、未知字段、`title>60`、`priority=9`、未知 `kind` 全部拒绝 | PASS |
| 16 | 系统提示词声明 5 种 `kind` + `dispatches/continue_task/after_task/priority/60` + 极简示例 | PASS |
| 17 | 超长投影按预算裁剪、尾部标记不泄漏、`prompt.py` 零 `detail` | PASS |
| 18 | 附件块与任务上下文指引（附件只进 user prompt） | PASS |
| 19 | 客户端畸形 `input_json_delta`（截断/非法/尾随）→ 规范 `error` 事件，不抛 `JSONDecodeError` | PASS |
| 20 | 客户端合法分片拼装 + 空输入降级为起始 `input` | PASS |
| 21 | 错误分支只返回安全类型名（凭据/Header/请求体不外泄） | PASS |

合计：21/21 PASS。

## 3. 变更量

### 提示词字符数（`agent/*.md` 合计）
| 项 | 改前 | 改后 |
| --- | --- | --- |
| `agent/SYSTEM.md` + `rules/*.md` | 806 字符 | 2490 字符 |
| 实际系统提示词（4 插件目录 + 1 条偏好 + 格式行） | 1272 字符 | 2956 字符 |

仍远低于 8000 预算，投影区可用余量 ≥ 4,900 字符；预算不足时 `build_router_prompt` 按 `max(400, budget - system - current - attachments - 64)` 硬裁剪。

### 代码行数（`git diff --stat` / `wc -l`）
| 文件 | 改前 | 改后 | 说明 |
| --- | --- | --- | --- |
| `agent/SYSTEM.md` | 7 | 30 | 5 种 Decision 字段表 + 极简示例 |
| `agent/rules/routing.md` | 5 | 9 | 附件 / 任务上下文 / 优先级 / 信息不足 |
| `agent/rules/safety.md` | 3 | 6 | external 提醒文案、注入防护 |
| `pivot_app/prompt.py` | 56 | 64 | 格式行收敛、预算常量、无 `detail` |
| `pivot_app/decision.py` | 77 | 102 | 平衡 JSON 解码 + `find_unknown_plugins` |
| `pivot_ai/client.py` | 99 | 113 | `safe_error_name` / `translate_event` 容错 |
| `plugins/*/SKILL.md`（3 个） | 各 3 | 15 / 16 / 16 | 执行边界 + 回执契约 |
| `tests/test_router_eval.py` | — | 255 | 新增 |

包体量：`pivot_ai` 111→119、`pivot_app` 1667→1693、`core_total` 4211→4245（上限 8000）；`tests_total` 1797→1986（上限 9000）。9 表 / 4 折叠字段 / 5 种 Decision 均未变。

## 4. 待接入 `runner.py` 的 2 处微小待办（本次未改，禁改清单内）

1. **`pivot_app/runner.py:30` 旧文案修正**
   现文案：`所选模型已失效。请在「设置 → 模型与用量」刷新并重新保存`
   事实：前端「设置」只有「外观 / 安全与记忆」两栏，模型选择入口是顶栏 **「Magpie 工作台」**（`AppShell.tsx:161`）。
   建议改为：`所选模型已失效。请在顶栏「Magpie 工作台 → Pivot2 主脑模型」刷新并重新保存`

2. **`Answer.dispatches` 插件校验接入**（`pivot_app/runner.py:102`）
   现逻辑只校验顶层 `decision.plugin`；嵌套 `dispatches[*].plugin` 会漏过重试，直到 `turns.py:_dispatch_spec` 抛 `ValueError`。
   建议：
   ```python
   from pivot_app.decision import find_unknown_plugins
   unknown = find_unknown_plugins(decision, self._plugins.names())   # 需给 PluginRegistry 加 names()
   if decision is not None and not unknown:
       return decision
   if decision is not None:
       error = f"unknown plugin {unknown[0]}"
   ```
   `find_unknown_plugins(decision, allowed_plugins)` 已就绪并被评测 10/11 覆盖；`PluginRegistry` 需补一个 `names()`（或复用 `list_views()`），属 `pivot_app/plugin/loader.py` 改动，需另行授权。

## 5. 说明与边界

- 全程未调用真实模型；评测只覆盖「提示词契约 / 解析 / 插件白名单 / 预算 / 客户端容错」这些确定性环节，真实模型的路由准确率仍待 V 阶段回放。
- `parse_decision` 行为升级：按文本顺序扫描所有 `{`，用 `JSONDecoder().raw_decode` 取**第一个能通过严格 Pydantic 校验的对象**（因此前置的诱饵 JSON 不会造成误判），无合法对象时抛 `JSONDecodeError`；`safe_parse_decision` 仍兜底为 `(None, error)`。
- 客户端：畸形 `input_json_delta` 现在返回 `StreamEvent(kind="error", error="JSONDecodeError")`，不再抛未捕获异常；上游异常仍只暴露 `type(exc).__name__`。
- `_translate_event` 保留为 `translate_event` 的别名，既有调用点不受影响。
