# Pivot2 插件开发手册（给 AI 开发代理）

**先分清「已导入」与「已启用」。** 页面导入只保存主人的私有工作流清单；要让代理实际调用，必须走受信目录的发布流程。技能、视图和执行器各有独立入口。

先写清楚：**谁在什么场景使用、输入是什么、最小权限是什么、怎样证明完成**。只改与答案对应的扩展点。核对当前分支的解析器、注册表与测试，再使用下面的示例。

| 你要做什么 | 应交付什么 | 入口或源码 |
| --- | --- | --- |
| 定义一种新任务，或将工作流交给主人审阅 | 声明式工作流 `plugin.yaml` | [清单解析器](../pivot_app/plugin/loader.py)、[内置样例](../plugins/research/plugin.yaml) |
| 给既有任务增加核对规范、服务或工具 | Skill 正文、单个 MCP 定义或 Tool 配置 | [能力校验](../pivot_app/capabilities.py)、[装配规则](../pivot_ledger/equipment.py) |
| 增加设置页、工作区、侧栏操作或产物视图 | 随产品构建的 React 模块 | [视图注册表](../frontend/src/registry/plugins.ts) |
| 接入受信 CLI、执行监测规则或 IM | 经运维审查的节点适配器或静态模块 | [执行器发现](../pivot_worker/executors.py)、[扩展登记](../pivot_worker/registry.py)、[IM 通道](../pivot_im/__init__.py) |

**插件不是内核补丁。** 不为某个业务在 AppShell、设置宿主、路由、调度或账本中加特判。若确实缺少通用宿主能力，先列出接口缺口和兼容性影响，独立评审。任务和事件只通过账本写入；前端使用真实投影与回执，不把导入成功、已排队或模型自述写成任务完成。

**给 AI 的最小交付要求：** 先说明为什么选择该扩展点，再给可直接保存的文件、适用版本、最小权限、一条应命中和一条不应命中的样例，以及实际验证结果。若需求涉及写入、联网或自定义界面，不要伪装成只读清单；指出需要的受信扩展和审批，等待确认。

## 1. 声明式工作流

### 最小清单

交付名为 `plugin.yaml` 的单个 UTF-8 文本文件。以下示例只做摘要核对，权限只读。不要把 Markdown 围栏、密钥、绝对路径、网址或命令写进文件。

```yaml
apiVersion: pivot.plugin/v1
name: brief-review
version: "1.0.0"
summary: 依据原文核对一份摘要
when_to_use: 用户同时给出原文和摘要，要求逐项核实事实时
access: readonly
outputs: [report]
runner: {executor: claude-code, model: workbuddy/hy4std, timeout_s: 300}
coordination:
  prompt: 逐条列出原文依据及差异。没有原文时请求补充，不推测结论。
ui: {renderer: report}
```

若在**隔离测试注册表**加载该清单，验收例为：“原文说周二发货，摘要写周三，请核对。”期望识别为 `brief-review`，保留两段输入，最终结果指出日期不一致并引用依据。只有摘要时应先补原文。只问“什么叫摘要”不需要派工。这是验收目标，清单本身不是确定性路由规则。

### 网页导入：只保存，不运行

1. 桌面左栏或手机底栏打开「插件」。**任务插件**是运行时已登记的工作流；**已导入**是主人私有的清单库；**技能与工具**另走能力接口。
2. 本机同源、已认证的主人选择「导入工作流」，进入「已导入」。选择单个 UTF-8 `plugin.yaml`，最多 16 KiB。点「预览工作流」把文本发给本机控制服务解析。逐项查看名称、版本、说明全文、权限、执行器、模型、超时、节点要求和协调提示。
3. 核对无误后由主人勾选确认，再点「确认导入」。重新读取清单列表，应显示 **已导入 · 未启用**。这一步不写源码目录、不登记到全局路由、不派单，也不会执行清单内容。没有运行时启用按钮。未经另行批准，不要自行把文件复制到扫描目录。

网页只接受目录契约的**只读子集**，下列限制优先于后面的通用字段说明：

- 显式提供 `apiVersion`、`name`、`version`、`summary`、`when_to_use`、`access: readonly`、`outputs: [report]` 和 `runner.executor: claude-code`、`runner.model`（仅 `workbuddy/hy4std` 或 `workbuddy/hy4flash`）。
- `inputs` 可省略、为 `{}` 或 `{goal: {type: string, required: true}}`；`requires` 可省略、为空列表或 `[os=linux]`。`ui.renderer` 只接受 `generic` 或 `report`；协调提示仅用简短单行文本。`skills`、`coordination.recommend`、`followups` 省略或为空。
- 版本为三段数字，每段 1–4 位，例如 `"1.0.0"`。名称和说明长度见下文。摘要、场景及提示只用单行普通文本；同名键、YAML 锚点、别名、自定义标签、脚本、地址、凭据不可用。不要提交目录、压缩包或可执行文件。

接口以 `/api/v1/user/plugins` 为基路径。契约见 `pivot_app/api/workflow_imports.py`、`pivot_app/plugin/imports.py:preview_manifest` 和 `frontend/src/contracts/workflow.ts`。不要把清单原文、认证信息或预览正文写入日志。

| 请求 | 行为 |
| --- | --- |
| `POST /preview`，正文 `{"manifest":"<整份 YAML 文本>"}` | 服务端解析并返回预览 `PluginView`。不落库，不加载 |
| `POST /import`，正文 `{"manifest":"<同一份文本>","sha256":"<预览返回值>","confirm":true}` | 仅确认后写私有库。不得自己生成摘要或复用另一份清单的确认 |
| `GET /imports` | 主人私有列表。读取失败不等于空库，401/403/404 时停止并检查访问条件，不能通过开启终端权限解决 |
| `GET` 基路径 | 当前路由目录。私有导入后，不应凭空多出新条目 |

- **预览与确认**：SHA-256 绑定提交给服务端的整段 UTF-8 文本，不是目录归档摘要。服务进程只保留最近 32 条预览，确认只对原主人有效，最长 10 分钟。换行或注释变更、预览过期或服务重启后都要重新预览。
- **保存与重试**：私有库保存规范化字段和指纹，不是原文件备份。服务重启后，同一主人凭证仍可读取；凭证轮换后旧库不再可见，不表示已删除。公网页面无权导入，切勿让用户复制或转发凭证。
- **同名处理**：与已注册插件重名会被拒绝。私有库内同名同摘要重复确认不会新增，同名不同内容不可覆盖，改版本号也不能当作升级。响应不明先重读列表，再决定是否重试。网页不能启用、停用或升级运行中的工作流。

### 已注册工作流：字段与运行链

- `apiVersion` 固定为 `pivot.plugin/v1`。`name` 用 `^[a-z][a-z0-9-]{1,39}$`，目录同名，整个目录集合中唯一。`version` 是发布标识，建议用有引号的语义版本；实际归档按 SHA-256 区分。未知字段不应写入。
- `summary` 最多 40 字，写清产出；`when_to_use` 最多 60 字，说明触发场景，避免“所有任务都用我”。[路由](../pivot_app/runner.py)读取有效插件名、权限、摘要、适用场景及 `inputs` 的键（默认展示 `goal`）。`inputs` 不会自动生成表单或参数校验器。`outputs` 和 `ui.renderer` 是声明，不能据此认定报告已经存在。
- [派单](../pivot_app/turns.py)只接受当前注册的插件。工作流 `requires` 指节点标签，如 `os=linux`；未满足时不可宣称已执行。`runner.executor` 选择执行器，`model` 是候选默认值，不能覆盖本次指定值或突破模型策略；`timeout_s` 范围 10–7200 秒。清单通过不代表节点已安装执行器。
- `access` 按需选择 `readonly`、`worktree` 或 `external`，默认只读。工作区写入不等于可推送；外部操作沿用每份作业的审批，参数或装备有变化不能沿用不匹配的批准。不要让提示词、前端按钮或能力配置扩大授权。
- [协调代理](../pivot_app/coordinator.py)读取 `coordination.prompt`（≤480 字）及 `recommend`（≤8 个 `skill:slug`、`mcp:slug` 或 `tool:slug`）。推荐只对已启用、权限及执行器匹配的候选生效，不安装、强制挂载或授权。目录版 `skills: [brief-check]` 是另一机制，要求 `runner.executor: claude-code` 且随包有 `skills/brief-check/SKILL.md`。
- 目录版可声明 `followups`，如 `{label: 继续核对, plugin: brief-review, goal: "复核：{goal}；原结论：{result}", "on": [done]}`。YAML 的 `"on"` 必须加引号，省略则默认 `done`。只替换 `{goal}`、`{result}`。[动作投影](../pivot_app/actions.py)仅在状态匹配且目标存在时提供动作，客户端不自行拼装命令。

### 受信目录的生命周期

受信的源码目录版将上例置于 `plugins/brief-review/plugin.yaml`。[应用启动](../pivot_app/main.py)按 `plugins/`、配置的 `plugin_paths` 扫描直接子目录，跳过隐藏目录及校验不通过的清单。**先单独校验，不靠重名覆盖**。不要放 Python、符号链接、私有配置或无关文件；同目录资源会进入归档。历史受信脚本目录不构成网页上传脚本的许可。

- 查询：`GET /api/v1/user/plugins` 或快照的 `plugins`。管理员重载是重新扫描，不是上传。未经授权不调用线上接口。
- 目录版上线、升级、停用均由管理员按发布流程处理：核对同名冲突，留存上一版完整目录，再增改或移出扫描路径，授权重载后核对清单与摘要。不要自行发明 `enabled` 字段。版本号不负责自动选取较高版本。
- 已派作业按名称和摘要取归档；注册表重载可保留本进程旧归档，不能把进程内缓存当永久备份。升级时检查在途任务及后续动作；需要回滚时按相同流程恢复原目录。停用不是取消在途任务或撤销已发生的外部操作。

## 2. 能力库：技能不是工作流

在「技能与工具」沿用原有技能编辑入口。下面是 `SKILL.md` 纯文本范例，可粘贴到技能正文；它不是「导入工作流」接受的文件：

```markdown
# 核对摘要
逐条列出原文依据和无法核实的陈述。缺少原文时标明未核实。
```

下面是同一技能的能力 API 定义，不是工作流，也不是要求用户上传 JSON。示例以只读、停用、不自动装配开始。

```json
{
  "kind": "skill", "slug": "brief-check", "name": "核对摘要",
  "summary": "检查摘要依据", "category": "review", "access_tier": "readonly",
  "executors": ["claude-code"], "requires": [], "enabled": false, "auto_attach": false,
  "content": "# 核对摘要\n逐条列出原文依据和无法核实的陈述。缺少原文时标明未核实。\n"
}
```

- [能力接口](../pivot_app/api/capabilities.py)以 `kind:slug` 为标识，`slug` 与工作流名称同规则。列表 `GET /api/v1/user/capabilities` 只读元数据；`?catalog_only=true` 返回可安装的内置技能及正文。自定义技能的原文需自行留存，不能拿空字段覆盖。技能正文非空、UTF-8 不超过 256 KiB。
- 经用户确认后用 `KernelTransport.writeCapability`，请求携带 `X-Command-Id`。对 `/api/v1/user/capabilities/{kind}/{slug}` 的 `PUT` 是创建或整份替换，更新保留已有开关；`PATCH` 只改 `enabled`、`auto_attach`；`DELETE` 移除库记录。首次导入检查重复标识，升级先比对原文和摘要，回滚用留存的原定义，开关另核对。
- 开启后才可作为候选，自动装配与启用是两个开关。卡片增减能力影响后续作业，不能改写已发作业。续作可沿用先前冻结的摘要，停用或删除的能力不会因旧引用自动恢复。
- 每次 MCP 导入一个服务，HTTP 仅 HTTPS，环境变量和请求头只填键名，值留空。只读任务不带 MCP。Tool 与 stdio MCP 会启动本地命令，只允许在受信本机控制台按政策安装。密钥、附件内容、终端票据、会话数据不得写入定义、日志、测试样例或截图。

## 3. 随产品构建的前端模块

前端插件是经审查的源码，**不是**上传 JSX、脚本、压缩包或远程 URL 即可执行。目录 `frontend/src/plugins/<name>/`；默认导出组件，在 [plugins.ts](../frontend/src/registry/plugins.ts) 的 `plugins` 数组登记。每类标识须非空且唯一。组件使用 `lazy` 按需加载，接入、升级、移除都走代码评审与构建。

创建 `frontend/src/plugins/example/Example.tsx`：

```tsx
import type { ScreenProps } from '../../registry/types'

export default function Example({ view }: ScreenProps) {
  return <p>当前已加载 {view.items.length} 项任务</p>
}
```

登记设置页（注册表已有 `Blocks`、`lazy`）：

```ts
{ settings: { id: 'example', title: '任务概览', order: 40, group: 'workspace',
  icon: Blocks, keywords: '数量', pane: lazy(() => import('../plugins/example/Example')) } },
```

| 扩展位 | 可复用的真实样例 | 关键契约 |
| --- | --- | --- |
| `settings` | [工具与技能](../frontend/src/plugins/capabilities/Capabilities.tsx) | `group` 取 `personal` 或 `workspace`，`order` 排序，`keywords` 供搜索 |
| `screen` | [日常对话](../frontend/src/plugins/daily/Daily.tsx) | `visible(view)` 与 `mount`；确认宿主有可达入口。按线程隔离草稿、附件和重试，卸载时取消读取 |
| `rail` | [智能问题反馈](../frontend/src/plugins/feedback/Feedback.tsx)、[RailActions](../frontend/src/registry/RailActions.tsx) | `icon`、可选 `touchIcon`、`mount({close})`；弹窗关闭恢复焦点，反馈历史只读当前设备授权范围 |
| `renderer` | [纯文本](../frontend/src/plugins/plain-text/PlainText.tsx)、[RendererProps](../frontend/src/registry/renderers.ts) | `kind` 与真实产物相同，`card` 按需预览；未知类型保留通用回退或下载，不直接渲染不可信 HTML |

只读 `ScreenProps.view`，动作优先用 `dispatch`；类型放 `frontend/src/contracts/`，网络只走 [KernelTransport](../frontend/src/lib/transport.ts)。用户明确操作才写入。样式限定在组件根，使用语义变量；明暗、键盘、手机触摸目标与错误态都要验。

## 4. 受信的后端扩展

`executor.toml` 是执行节点的 CLI 适配器配置，**不是**工作流导入格式。只有运维审查并预装二进制后，才在节点的 `<state_dir>/executors/<name>/executor.toml` 定义；还需要在 Worker 配置 `executors` 中启用对应名称。示例如下，路径仅示意，能力必须与实际实现一致：

```toml
name = "brief-review"
binary = "/opt/bin/brief-review"
args_template = ["--input", "{goal}", "--workspace", "{workspace}"]
capabilities = ["stream", "interrupt"]
```

- [声明式执行器](../pivot_worker/declarative.py)传递独立参数，不拼 Shell 命令。普通行是进展；必须输出合法最终 JSON 回执，例如 `{"kind":"completed","summary":"已核对合成样例：日期不一致"}`。只在真正完成时报告完成。解析配置不代表已安装或能运行。
- 自定义执行器实现 `ExecutorAdapter.probe/build_cmd/parse/cancel`；执行器和纯函数监测规则由 `pivot_worker/registry.py:extend` 通过 `register` 登记，拒绝重复名称。规则只读数据，不写账本。
- IM 通道由 `pivot_im.register(name, send)` 静态登记，`send(session_id, task_id, reason)` 为异步函数。默认不对外发送；需明确配置、授权目的地，只传必要的脱敏信息。

## 5. 最短验证路径

从仓库根目录、已安装项目依赖的 Python 3.11/3.12 环境执行。以下只校验本地文件与合成数据，不连模型、服务或数据库。

```sh
python -B -m pivot_app.plugin.cli validate plugins/research
python -B -m pytest -q -p no:cacheprovider \
  tests/test_router_eval.py::test_case09_external_gate_reminder \
  tests/test_router_eval.py::test_case10_unknown_plugin_top_level \
  tests/test_router_eval.py::test_case11_unknown_plugin_nested_dispatches \
  tests/test_m20_actions.py::test_case08_followup_on_defaults_to_done_and_honours_explicit_states \
  tests/test_m20_actions.py::test_case09_followup_to_unknown_plugin_is_not_offered \
  tests/test_m20_actions.py::test_case10_goal_template_supports_only_goal_and_result
```

直接从本手册提取示例，分别跑严格的网页预览解析器和受信目录校验，再在临时注册表检查合成派单计划、能力及执行器配置。两种校验不能相互替代。不会安装内容、写入私有库或启动执行器。

```sh
python -B - <<'PY'
import hashlib, json, re
from pathlib import Path
from tempfile import TemporaryDirectory
from pivot_app.capabilities import validate, record_of
from pivot_app.decision import Dispatch
from pivot_app.plugin import PluginRegistry, validate_plugin_dir
from pivot_app.plugin.imports import preview_manifest
from pivot_app.turns import make_plan
from pivot_worker.declarative import load_toml_executor

guide = Path("docs/PLUGIN_DEV_GUIDE.md").read_text(encoding="utf-8")
def block(lang):
    return re.search(r"(?ms)^```" + lang + r"\n(.*?)^```$", guide)[1]

source = block("yaml")
preview = preview_manifest(source)
assert preview["sha256"] == hashlib.sha256(source.encode("utf-8")).hexdigest()
assert preview["name"] == "brief-review" and preview["access"] == "readonly"

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    plugin = root / "brief-review"
    plugin.mkdir()
    (plugin / "plugin.yaml").write_text(source, encoding="utf-8")
    manifest, errors, warnings = validate_plugin_dir(plugin, known_executors={"claude-code"})
    assert manifest and not errors and not warnings, (errors, warnings)
    registry = PluginRegistry([root])
    loaded = registry.get("brief-review")
    assert loaded and registry.names() == {"brief-review"}
    decision = Dispatch(plugin=loaded.manifest.name, goal="核对合成样例", title="核对摘要")
    plan = make_plan("demo", "tester", 1, decision, registry)
    assert plan.effects[0].task.plugin_sha256 == loaded.sha256
    registry.reload()
    assert registry.get("brief-review").sha256 == loaded.sha256
    skill = validate(json.loads(block("json")), kind="skill", slug="brief-check")
    assert skill.content == block("markdown") and not record_of(skill)["enabled"]
    cfg = root / "executor.toml"
    cfg.write_text(block("toml"), encoding="utf-8")
    assert load_toml_executor(cfg).name == "brief-review"
print("OK: preview / manifest / plan / skill / adapter")
PY
```

前端有完整依赖时，在隔离副本跑 `cd frontend && npm --offline test -- --maxWorkers=2 tests/plugin-library.test.tsx tests/phase-one.test.ts tests/feedback.test.ts tests/workspace-flow.test.ts && npm --offline run build`。仅测试和构建，不启动开发代理、预览服务或真实执行节点。

**提交前核对**

- [ ] 正常输入、空输入、错误格式、重复名称和未知插件都有明确结果；拒绝越权和不受支持的文件。
- [ ] 合成文件预览后撤销，确认零写入；换文件、错摘要或缺确认不能保存。成功后只在私有库出现，不进全局目录，不生成任务。技能停用、替换、失败重试不能改写已发作业或其他会话。
- [ ] 说明验证范围、未验证项及回滚办法。清单验证、离线计划、浏览器模拟、真实执行分别报告，不把前一步当作后一步的证据。
