import type { CapabilityDefinition, CapabilityView, Kind, Server } from '../../contracts/capabilities'

export const tiers = { readonly: '只读', worktree: '工作区写入', external: '外部操作' }
export const split = (text: string) => text.split(/[,，\s]+/).filter(Boolean)
export function metadata(c: CapabilityView): CapabilityDefinition {
  const { kind, slug, name, summary, category, access_tier, executors, requires, enabled, auto_attach } = c
  return { kind, slug, name, summary, category, access_tier, executors, requires, enabled, auto_attach }
}
export function blank(kind: Kind): CapabilityDefinition {
  return { kind, slug: '', name: '', summary: '', category: '', access_tier: 'readonly', executors: ['claude-code'], requires: [], enabled: true, auto_attach: false }
}
export function localConsole() {
  return ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
}
function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('请提供 MCP JSON 对象')
  return value as Record<string, unknown>
}
export function keys(names: string[]) {
  if (names.some(k => !/^[A-Z][A-Z0-9_]{0,63}$/.test(k))) throw new Error('只接受大写环境变量名，请勿填写值')
  return Object.fromEntries(names.map(k => [k, '']))
}
function env(value: unknown) {
  const fields = object(value ?? {})
  if (Object.values(fields).some(v => v !== '')) throw new Error('环境变量和请求头仅接受键名，值必须留空')
  return keys(Object.keys(fields))
}
export function commandArgs(command: unknown, args: unknown) {
  if (typeof command !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}$/.test(command)) throw new Error('请提供独立的命令名')
  if (!Array.isArray(args) || args.length > 32 || args.some(a => typeof a !== 'string' || a.length > 1024 || /token|secret|password|api[-_]?key|bearer|:\/\/[^/]*@/i.test(a))) throw new Error('参数格式错误或含敏感信息，请检查')
  return { command, args: args as string[] }
}
export function parseServer(raw: unknown): Server {
  const s = object(raw)
  const type = s.type ?? (s.url ? 'http' : 'stdio')
  const allowed = type === 'http' ? ['type','url','headers'] : ['type','command','args','env']
  if (Object.keys(s).some(k => !allowed.includes(k))) throw new Error('MCP 有不支持或冲突的字段')
  if (type === 'stdio') return { type, ...commandArgs(s.command, s.args ?? []), env: env(s.env) }
  if (type !== 'http' || typeof s.url !== 'string' || !s.url.startsWith('https://')) throw new Error('请使用 HTTPS 地址或 stdio 配置')
  const url = new URL(s.url)
  if (url.username || url.password || url.search || url.hash) throw new Error('地址不能包含用户信息、参数或片段')
  return { type, url: s.url, headers: env(s.headers) }
}
export function parsePaste(text: string) {
  let raw: unknown
  try { raw = JSON.parse(text) } catch { throw new Error('无法解析 JSON') }
  const root = object(raw)
  if ('command' in root || 'url' in root) return { slug: '', server: parseServer(root) }
  const entries = Object.entries(object(root.mcpServers ?? root))
  if (entries.length !== 1) throw new Error('每次只能导入一个 MCP 服务')
  const [slug, config] = entries[0]!
  return { slug, server: parseServer(config) }
}
