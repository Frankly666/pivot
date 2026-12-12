# Pivot2 插件开发手册

阶段一使用受信任的静态模块。每个扩展在 `frontend/src/plugins/<name>/` 自包含，在 `frontend/src/registry/plugins.ts` 的 `plugins` 数组加入一项。注册表检查同类型重名，`lazy` 在首次打开时才加载组件。`settings.ts`、`screens.ts`、`renderers.ts` 保留兼容导出。

## 冻结范围

- 不在 AppShell、SettingsModal、对话宿主、调度、账本、数据库、Worker 或 vendor 中添加插件分支。前端插件与后端 `pivot.plugin/v1` 工作流清单相互独立。
- 只读 `ScreenProps.view` 投影。优先用 `dispatch`，新增类型集中在 `frontend/src/contracts/`，网络请求只走 `KernelTransport`，不拼主机地址。只在用户操作后写入，异步读取在卸载时中止。
- 不加载远程脚本，不内嵌未过滤 HTML，不记录密钥、终端票据或附件内容。保持明暗语义变量，样式限定在组件根类。超过 400 行拆分。

## 设置页最小模板

创建 `frontend/src/plugins/example/Example.tsx`，默认导出组件。

```tsx
import type { ScreenProps } from '../../registry/types'

export default function Example({ view }: ScreenProps) {
  return <p>当前任务数 {view.items.length}</p>
}
```

在 `plugins` 数组加入以下对象。`group` 可选 `personal` 和 `workspace`，搜索索引读取标题和 `keywords`。独立工作区屏幕可使用下面第二项，按需选用。

```ts
{ settings: { id: 'example', title: '任务概览', order: 40, group: 'workspace', icon: Blocks, keywords: '数量', pane: lazy(() => import('../plugins/example/Example')) } },
{ screen: { id: 'overview', title: '概览', visible: view => view.connected, mount: lazy(() => import('../plugins/example/Example')) } },
```

完整样例见 `plugins/capabilities/`。能力列表和内置目录由 `capabilities(false | true)` 获取。新建、替换、开关和移除由 `writeCapability` 传递 `X-Command-Id`。只有内置目录含正文，摘要相同时才回填。MCP 每次导入一个服务，环境变量或请求头只允许键名和空值。命令型能力遵循本机安装限制，外部操作沿用内核审批。

## 产物最小模板

创建 `frontend/src/plugins/summary/Summary.tsx`。

```tsx
import type { RendererProps } from '../../registry/renderers'

export default function Summary({ artifact, href }: RendererProps) {
  return <a download href={href}>{artifact.title || artifact.kind}</a>
}
```

在 `plugins` 数组登记内核实际返回的 `kind`。

```ts
{ renderer: { kind: 'summary', card: lazy(() => import('../plugins/summary/Summary')) } },
```

`TaskBrief` 和流程线共用预览入口，未注册类型保留下载。按需读取、取消和截断参见 `plugins/plain-text/PlainText.tsx`。`fetchArtifact` 当前读取完整响应，截断只限制解码与显示。

## 在仓库根目录验证

```sh
claude -p --model workbuddy/hy4std --effort max "按 AGENTS.md 只读验证，不改源码，不调用其他模型。在 frontend 依次运行 npm run typecheck、npm test -- tests/phase-one.test.ts tests/workspace-flow.test.ts、npm test、npm run build，分别记录退出码和失败原文。构建会更新本地 19127 静态预览。"
```

检查设置搜索、分组、明暗主题、未知产物下载和按需加载。后端各项路径均相对于仓库根目录。

## 能力插件

在「工具与技能」安装以下只读技能，或通过 `KernelTransport.writeCapability('skill', 'brief-check', {method:'PUT', body})` 写入同一份定义。只用本机控制台安装命令型能力。`PIVOT_CAPABILITY_KEYS` 在执行机显式列出允许回报的环境变量名，以逗号分隔。仅显示存在性，缺失节点回报表示未知。

```json
{"kind":"skill","slug":"brief-check","name":"核对摘要","summary":"检查摘要依据","category":"review","access_tier":"readonly","executors":["claude-code"],"requires":[],"auto_attach":false,"enabled":true,"content":"# 核对摘要\n列出每条结论的依据和不确定项。"}
```

协调代理看见候选键 `skill:brief-check`。卡内「本卡工具与技能」只影响后续作业。`readonly` 禁止 MCP，`external` 逐作业批准。不要把配置值、终端票据或附件正文写入清单、事件或日志。

## 工作流插件

在 `plugins/brief-review/plugin.yaml` 保存以下清单。启动时扫描，无需修改注册表。工作流目录禁止 Python 和符号链接。`coordination` 可省略，`recommend` 只提供候选提示。若设置 `skills: [brief-check]` 必须同时提供 `skills/brief-check/SKILL.md`。

```yaml
apiVersion: pivot.plugin/v1
name: brief-review
version: 1.0.0
summary: 核查摘要依据
when_to_use: 需要逐条核对摘要与输入时
access: readonly
requires: [os=linux]
outputs: [report]
runner: {executor: claude-code, model: workbuddy/hy4std, timeout_s: 300}
coordination:
  prompt: 先检查证据，再列出无法核实的事项。
  recommend: ["skill:brief-check"]
ui: {renderer: report}
```

## 后端适配器

仅安装运维信任的适配器。调度、路由、租约、权限检查、账本和前端主壳保持冻结。`WorkerHost` 自动扫描执行机 `<state_dir>/executors/<name>/executor.toml`，并只启用 `enabled_executors` 列出的名称。下例假定本地已安装 `brief-review`，每行输出一个真实进展，结束时输出含 `kind` 与 `summary` 的 JSON 回执，例如 `completed` 或 `terminal_failure`。禁止拼接 Shell 字符串。

```toml
name = "brief-review"
binary = "/opt/bin/brief-review"
args_template = ["--input", "{goal}", "--workspace", "{workspace}"]
capabilities = ["stream", "interrupt"]
```

自定义执行器和探针在 `pivot_worker/registry.py` 的 `extend` 内登记。适配器实现 `ExecutorAdapter` 的 `probe/build_cmd/parse/cancel`，参照 `pivot_worker/declarative.py`。探针为同步纯函数，只看最近十条摘要和当前结构化明细，返回布尔值，不写账本。

```python
# pivot_worker/rules.py
def repeated_timeout(rows, detail):
    return len(rows) >= 4 and all('timeout' in row.lower() for row in rows[-4:])

# 在 extend(executors, rules) 内登记
from pivot_worker.rules import repeated_timeout
register(rules, 'repeated_timeout', repeated_timeout)
```

IM 在 `pivot_im/__init__.py` 末尾登记。默认无外发通道，需主人明确启用和配置目的地。只发送已脱敏的任务标识与根因。以下本地适配器仅记录任务标识。

```python
async def local_notice(session_id, task_id, reason):
    logging.info('任务 %s 需要处理', task_id)

register('local-notice', local_notice)
```

## 后端校验

在仓库根目录执行，校验最小插件时将 `plugins/research` 换成清单目录。测试库由 pytest 临时创建，禁止指向在役库。

```sh
claude -p --model workbuddy/hy4std --effort max "只读验证，不改源码，不调用其他模型。在仓库根目录设置 export PYTHONPATH=.，使用已安装项目及 test 依赖的环境运行 .venv/bin/python -m pivot_app.plugin.cli validate plugins/research 和 .venv/bin/python -m pytest tests/test_scopes.py tests/test_walker_takeover.py -q，回传退出码及失败栈。"
```
