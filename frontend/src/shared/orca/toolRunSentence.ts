import { isToolCallBlock, type NativeChatBlock, type NativeChatMcpIdentity } from './blockTypes'

export type NativeChatToolCategory =
  | 'read' | 'search' | 'listFiles' | 'unknown' | 'fileChange' | 'webSearch'
  | 'browser' | 'mcpToolCall' | 'subAgentActivity' | 'todoList' | 'other'

export type NativeChatToolRunSentenceWords = {
  continuation?: (clause: string) => string
  clause: (category: NativeChatToolCategory, count: number, live: boolean) => string
  pair: (first: string, second: string) => string
  list: (leading: readonly string[], last: string) => string
}

const COMMAND_TOOLS = new Set(['bash', 'shell', 'powershell', 'terminal', 'execute', 'run_command', 'run_commands', 'run_shell_command', 'shell_command', 'exec_command', 'run_terminal_cmd', 'run_terminal_command'])
const EDIT_TOOLS = new Set(['edit', 'multiedit', 'write', 'str_replace', 'apply_patch', 'write_to_file', 'write_file', 'replace_file_content', 'multi_replace_file_content', 'edit_file'])
const CATEGORIES = new Map<string, NativeChatToolCategory>([
  ['read', 'read'], ['read_file', 'read'], ['view_file', 'read'], ['search', 'search'], ['list', 'listFiles'],
  ['grep_search', 'search'], ['find_by_name', 'search'], ['list_dir', 'listFiles'], ['search_web', 'webSearch'],
  ['read_url_content', 'webSearch'], ['exec', 'unknown'], ['local_shell', 'unknown'], ['diff', 'fileChange'],
  ['grep', 'search'], ['glob', 'search'], ['task', 'subAgentActivity'], ['agent', 'subAgentActivity'],
  ['subagent', 'subAgentActivity'], ['webfetch', 'webSearch'], ['todowrite', 'todoList'],
  ['update_plan', 'todoList'], ['update_steps', 'todoList'], ['web search', 'webSearch'],
  ['websearch', 'webSearch'], ['web_search', 'webSearch'],
])

function normalizedInput(input: unknown): unknown {
  if (typeof input !== 'string') return input
  const trimmed = input.trimStart()
  if (trimmed[0] !== '{' && trimmed[0] !== '[') return input
  try { return JSON.parse(input) as unknown } catch { return input }
}
function commandInput(input: unknown): string | null {
  const value = normalizedInput(input)
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  const command = record.command ?? record.cmd
  if (typeof command === 'string') return command.trim() || null
  if (Array.isArray(command) && command.every((part) => typeof part === 'string')) return command.join(' ').trim() || null
  return null
}
function mcpIdentity(name: string, identity?: NativeChatMcpIdentity): boolean {
  if (name.trim().toLowerCase().startsWith('mcp__')) return true
  return Boolean(identity?.server && identity.tool)
}
function isBrowserCommand(input: unknown): boolean {
  const command = commandInput(input)
  if (!command) return false
  return /(?:^|\s)orca\s+(?:browser|snapshot|screenshot|goto|back|reload|forward|eval|scroll|wait|pdf|click|fill|type|select|check|uncheck|focus|clear|keypress|hover|drag|upload|find|download|open-url|tab|cookie|capture|console|network|viewport|geolocation|storage)\b/i.test(command)
}
function category(name: string, identity?: NativeChatMcpIdentity, input?: unknown): NativeChatToolCategory {
  const word = name.trim().toLowerCase()
  if (mcpIdentity(word, identity)) return 'mcpToolCall'
  if (COMMAND_TOOLS.has(word)) return isBrowserCommand(input) ? 'browser' : 'unknown'
  return CATEGORIES.get(word) ?? (EDIT_TOOLS.has(word) ? 'fileChange' : 'other')
}
function commandPreview(input: unknown): string | null {
  const command = commandInput(input)
  if (!command) return null
  return command.replace(/^\s*(?:bash|sh|zsh)\s+-c\s+['"]?/, '').replace(/['"]$/, '').trim() || null
}

export function nativeChatToolRunClauses(calls: readonly { name: string; input?: unknown; mcpIdentity?: NativeChatMcpIdentity }[]): { category: NativeChatToolCategory; count: number }[] {
  const counts = new Map<NativeChatToolCategory, number>()
  for (const call of calls) {
    const kind = category(call.name, call.mcpIdentity, call.input)
    counts.set(kind, (counts.get(kind) ?? 0) + 1)
  }
  return [...counts].map(([kind, count]) => ({ category: kind, count }))
}

function joinClauses(clauses: readonly string[], words: NativeChatToolRunSentenceWords): string {
  const continued = clauses.map((clauseText, index) => index === 0 || !clauseText ? clauseText : words.continuation?.(clauseText) ?? `${clauseText[0]!.toLocaleLowerCase()}${clauseText.slice(1)}`)
  if (continued.length < 2) return continued[0] ?? ''
  if (continued.length === 2) return words.pair(continued[0]!, continued[1]!)
  return words.list(continued.slice(0, -1), continued.at(-1) ?? '')
}

export function nativeChatToolRunSentence(blocks: readonly NativeChatBlock[], { live = false }: { live?: boolean }, words: NativeChatToolRunSentenceWords): string | null {
  const calls = blocks.filter(isToolCallBlock)
  if (!calls.length) return null
  if (calls.length === 1 && !live) {
    const command = commandPreview(calls[0]!.input)
    if (command) return command
  }
  return joinClauses(nativeChatToolRunClauses(calls).map(({ category: kind, count }) => words.clause(kind, count, live)), words)
}
