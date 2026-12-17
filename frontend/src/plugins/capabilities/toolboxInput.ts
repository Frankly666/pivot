import { visit } from 'jsonc-parser'
import { publishedSkill, toolboxDraft, toolboxSlug, type ToolboxDraft, type ToolboxSource } from '../../contracts/toolbox'
import type { CapabilityView } from '../../contracts/capabilities'
import { TransportError } from '../../lib/transport'

export const MAX_SOURCE = 16 * 1024
const researchDigest = 'c1ad81048af3b19568775f5337a35ea9e391f87155e502c4449181393f135614'
const invalid = '内容无效或无法核对，已停止。请重新选择或检查原文。'
const onlyMcp = '仅支持 mcpServers 中的一个公开 HTTPS 服务，只能含 url 和可选的 type: "http"。不能含密钥、请求头、参数或本地命令。'
const size = (text: string) => new TextEncoder().encode(text).length

async function contentHash(text: string) {
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('')
}

/** Copy the vetted, current built-in recipe only after an explicit click.
 * A matching name alone does not establish what the catalog is serving.
 * This is NOT a historical copy of a job or its equipment. */
export async function researchTemplate(rows: readonly CapabilityView[]) {
  const matches = rows.filter(row => row.kind === 'skill' && row.slug === 'research--research')
  const row = matches[0]
  if (matches.length !== 1 || row?.source !== 'builtin' || row.access_tier !== 'readonly' ||
      !row.content || row.sha256 !== researchDigest || await contentHash(row.content) !== researchDigest) {
    throw new Error('未找到可核对的只读研究配方。请选择通用步骤或自行填写。')
  }
  return row.content
}

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(onlyMcp)
  return value as Record<string, unknown>
}

function singleService(text: string) {
  try {
    const root = object(JSON.parse(text))
    const servers = object(root.mcpServers)
    const entries = Object.entries(servers)
    if (Object.keys(root).length !== 1 || entries.length !== 1) throw new Error()
    const [slug, entry] = entries[0]!
    const service = object(entry)
    if (!toolboxSlug.test(slug) || Object.keys(service).some(key => !['url', 'type'].includes(key)) ||
        (service.type !== undefined && service.type !== 'http') || typeof service.url !== 'string') throw new Error()
    // JSON.parse alone silently ignores duplicate fields. Never upload the
    // original text when a shadowed value could contain private material.
    const seen: Set<string>[] = []
    visit(text, {
      onObjectBegin() { seen.push(new Set()) },
      onObjectEnd() { seen.pop() },
      onObjectProperty(key) {
        const keys = seen[seen.length - 1]!
        if (keys.has(key)) throw new Error()
        keys.add(key)
      },
    })
    const address = new URL(service.url)
    if (!/^https:\/\/[a-z0-9.-]+(?:\/(?:[a-z0-9_-]{1,24}\/){0,4}[a-z0-9_-]{0,24})?$/.test(service.url) ||
        !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$/.test(address.hostname) ||
        address.hostname.length > 253 ||
        /\.(local|localhost|internal|lan|home|localdomain|intranet|corp|private|test|invalid|onion|arpa|nip\.io|sslip\.io)$/.test(address.hostname) ||
        (service.url !== address.href && service.url + '/' !== address.href)) throw new Error()
    return slug
  } catch { throw new Error(onlyMcp) }
}

export function checkText(text: string) {
  if (/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u202A-\u202E\u2066-\u2069\uFEFF\uD800-\uDFFF]/u.test(text)) {
    throw new Error('请移除二进制、异常编码或隐藏方向控制字符。')
  }
  if (/(?:password|passwd|secret|token|api[_-]?key|authorization|cookie|口令|密码|密钥|令牌)["']?\s*[:=：]|\b(?:Bearer|Basic)\s+\S+|-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-|gh[pousr]_)[\w-]{12,}|:\/\/[^\s/]*@/i.test(text)) {
    throw new Error('内容疑似含凭据。请在原文件中移除后再试。')
  }
}

export function validateSource(source: ToolboxSource): ToolboxSource {
  const text = source.content
  if (!text.trim()) throw new Error('请选择文件或填写内容。')
  if (size(text) > MAX_SOURCE) throw new Error('每份草稿最多 16 KiB。')
  checkText(text)
  if (source.name) checkText(source.name)
  if (source.slug && !toolboxSlug.test(source.slug)) throw new Error('标识需为 2–40 位小写字母、数字或短横线，以字母开头。')
  if (source.kind === 'mcp') {
    const slug = singleService(text)
    if (source.slug && slug !== source.slug) throw new Error('请直接在 JSON 里修改服务标识。')
  } else {
    if (/^\s*(?:\{|\[\s*[\[{"\]]|apiVersion:\s*pivot\.plugin\/)|["'](?:role|messages|mcpServers)["']\s*:|^[ \t]*(?:assistant|system|user|developer|tool|用户|助手|系统|工具)\s*[:：]|<[\/!?a-z]|^[ \t]*(?:\x60{3}|~{3})|^\s*(?:command|env|headers|mcpServers|allowed-tools)\s*:/im.test(text)) {
      throw new Error('只支持不含原始对话、HTML、代码块或命令配置的技能步骤。')
    }
    const lines = text.trim().split(/\r?\n/)
    if (lines[0]?.trim() === '---') {
      const end = lines.indexOf('---', 1)
      const keys = lines.slice(1, end).map(line => /^(name|description):[ \t]*([^!&*|>{}\[\]#\s].{0,199})$/.exec(line)?.[1])
      if (end === -1 || !lines.slice(end + 1).some(line => line.trim()) ||
          keys.includes(undefined) || new Set(keys).size !== keys.length) {
        throw new Error('技能文件头只支持单行 name、description，字段不可重复，且需要正文。')
      }
    }
  }
  return source
}

export async function readToolboxFile(file: Pick<File, 'name' | 'size' | 'arrayBuffer'>) {
  const kind = file.name === 'SKILL.md' ? 'skill' : /\.json$/i.test(file.name) ? 'mcp' : null
  if (!kind) throw new Error('请选择一份 SKILL.md 或 MCP .json 文件，不支持压缩包。')
  if (file.size > MAX_SOURCE) throw new Error('文件超过 16 KiB。')
  let content: string
  try { content = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()) }
  catch { throw new Error('无法读取文件，请使用 UTF-8 文本。') }
  return validateSource({ kind, content })
}

export function checkedDraft(raw: unknown, source?: ToolboxSource) {
  const res = toolboxDraft.safeParse(raw)
  if (!res.success) throw new Error(invalid)
  const row = res.data
  validateSource(row)
  checkText(row.summary)
  if (source && (source.kind !== row.kind || source.content !== row.content ||
      (source.name && source.name !== row.name) || (source.slug && source.slug !== row.slug))) throw new Error(invalid)
  return row
}

/** A future or incompatible definition is neither a reason to expose its
 * contents nor a reason to deny access to every other draft in the library. */
export function checkedLibrary(raw: unknown) {
  if (!Array.isArray(raw) || raw.length > 64) throw new Error(invalid)
  const unique = new Map<string, ToolboxDraft | null>()
  for (const item of raw) {
    try {
      const draft = checkedDraft(item)
      const id = draft.kind + '/' + draft.slug
      unique.set(id, unique.has(id) ? null : draft)
    } catch { /* Count only. Do not retain or display the invalid item. */ }
  }
  const rows = [...unique.values()].filter((row): row is ToolboxDraft => row !== null)
  return { rows, rejected: raw.length - rows.length }
}

export async function checkedPublication(raw: unknown, row: ToolboxDraft) {
  const p = publishedSkill.safeParse(raw)
  return row.kind === 'skill' && p.success && row.slug === p.data.slug && row.name === p.data.name &&
    p.data.sha256 === await contentHash(row.content)
}

export function requestError(err: unknown, writing: boolean) {
  const status = err instanceof TransportError ? err.status : 0
  if ([401, 403, 404].includes(status)) return '仅本机同源的主人会话可以访问私有草稿。当前无权限或服务未开放。'
  if (err instanceof TransportError && status === 409 && err.message === '私有草稿数量已达上限。') return '私有草稿数量已达上限。'
  if (status === 409 || status === 412) return '标识冲突、草稿已变化或预览过期。不会替换原项，请核对目录或改名后重新预览。'
  if (status === 413) return '草稿或目录超过限制。单份内容最多 16 KiB。'
  if ([400, 415, 422].includes(status)) return '校验未通过。请检查格式、内容、标识和敏感数据。'
  return writing ? '未能核对保存结果。请先重新打开对应目录核对，不要重复提交。' : '读取或校验失败，请核对连接后重试。'
}
