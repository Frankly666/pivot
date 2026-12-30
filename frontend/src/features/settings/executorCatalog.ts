/** Static, product-visible executor class catalog (SA-24). Never lists competitor product names. */

export type CatalogGroup = 'worker' | 'magpie-soon'
export type IconKey = 'claude-code' | 'codex' | 'pi' | 'cursor' | 'gemini' | 'opencode' | 'goose'

export interface ExecutorCatalogEntry {
  readonly id: string
  readonly label: string
  readonly group: CatalogGroup
  readonly iconKey: IconKey
  readonly magpieAgent: string
  readonly groupLabel: string
}

const WORKER_GROUP = '可接 worker'
const SOON_GROUP = 'Magpie 可配'

/** Ordered: first-wave worker-capable classes, then gray/soon classes. */
export const EXECUTOR_CATALOG: readonly ExecutorCatalogEntry[] = [
  { id: 'claude-code', label: 'Claude Code', group: 'worker', iconKey: 'claude-code', magpieAgent: 'claude', groupLabel: WORKER_GROUP },
  { id: 'codex', label: 'Codex', group: 'worker', iconKey: 'codex', magpieAgent: 'codex', groupLabel: WORKER_GROUP },
  { id: 'pi', label: 'Pi', group: 'worker', iconKey: 'pi', magpieAgent: 'pi', groupLabel: WORKER_GROUP },
  { id: 'cursor', label: 'Cursor CLI', group: 'worker', iconKey: 'cursor', magpieAgent: 'cursor', groupLabel: WORKER_GROUP },
  { id: 'gemini', label: 'Gemini CLI', group: 'magpie-soon', iconKey: 'gemini', magpieAgent: 'gemini', groupLabel: SOON_GROUP },
  { id: 'opencode', label: 'OpenCode', group: 'magpie-soon', iconKey: 'opencode', magpieAgent: 'opencode', groupLabel: SOON_GROUP },
  { id: 'goose', label: 'Goose', group: 'magpie-soon', iconKey: 'goose', magpieAgent: 'goose', groupLabel: SOON_GROUP },
]

/** Classes allowed into the rail and eligible for the real local-setup + worker enrollment path. */
export const WORKER_CLASSES: readonly string[] = EXECUTOR_CATALOG.filter((entry) => entry.group === 'worker').map((entry) => entry.id)
export const DEFAULT_CLASSES: readonly string[] = ['claude-code', 'codex', 'pi']
export const CATALOG_GROUPS: readonly { readonly key: CatalogGroup; readonly label: string }[] = [
  { key: 'worker', label: WORKER_GROUP },
  { key: 'magpie-soon', label: SOON_GROUP },
]

export const CATALOG_LABELS: Readonly<Record<string, string>> = Object.fromEntries(
  EXECUTOR_CATALOG.map((entry) => [entry.id, entry.label]),
)

export const catalogEntry = (id: string): ExecutorCatalogEntry | undefined => EXECUTOR_CATALOG.find((entry) => entry.id === id)

export const GUIDES: Record<string, { use: string; url: string; command: string }> = {
  'claude-code': { use: '读懂代码库，分步修改并运行测试', url: 'https://code.claude.com/docs', command: 'claude' },
  codex: { use: '编写代码、审查变更和修复缺陷', url: 'https://github.com/openai/codex', command: 'codex' },
  cursor: { use: '在终端中搜索项目并编辑多个文件', url: 'https://cursor.com/cli', command: 'cursor-agent' },
  pi: { use: '用轻量命令行助手处理脚本与代码', url: 'https://pi.dev', command: 'pi' },
  gemini: { use: 'Google 官方命令行 Agent，支持 ACP 标准协议', url: 'https://github.com/google-gemini/gemini-cli', command: 'gemini' },
  opencode: { use: '开源多模型编程 Agent，原生支持 ACP 协议', url: 'https://opencode.ai', command: 'opencode' },
  goose: { use: 'Block 开源通用 Agent，原生支持 ACP 与 MCP', url: 'https://block.github.io/goose/', command: 'goose' },
}

export interface AgentInstallMeta {
  readonly protocol: 'native' | 'acp'
  readonly installCmd: string
}

export const AGENT_INSTALL_META: Readonly<Record<string, AgentInstallMeta>> = {
  'claude-code': { protocol: 'native', installCmd: 'npm install -g @anthropic-ai/claude-code' },
  codex: { protocol: 'native', installCmd: 'npm install -g @openai/codex' },
  cursor: { protocol: 'native', installCmd: 'curl https://cursor.com/install -fsS | bash' },
  pi: { protocol: 'native', installCmd: 'npm install -g @earendil-works/pi-coding-agent' },
  gemini: { protocol: 'acp', installCmd: 'npm install -g @google/gemini-cli' },
  opencode: { protocol: 'acp', installCmd: 'npm install -g opencode-ai' },
  goose: { protocol: 'acp', installCmd: 'curl -fsSL https://github.com/block/goose/releases/download/stable/download_cli.sh | bash' },
}
