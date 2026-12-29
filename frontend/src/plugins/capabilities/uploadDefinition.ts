import { toolboxSlug } from '../../contracts/toolbox'
import type { MarketplaceKind } from '../../contracts/marketplace'
import { localConsole, parsePaste } from './definitions'
import { checkText, MAX_SOURCE } from './toolboxInput'

export type UploadMetadata = { slug: string; name: string; summary: string }
const emptyMetadata: UploadMetadata = { slug: '', name: '', summary: '' }

// Read display metadata only. Keep the original Markdown or YAML for the installer.
function yamlField(lines: string[], key: string) {
  const match = lines.find(line => line.startsWith(key + ':'))
  if (!match) return ''
  const raw = match.slice(key.length + 1).trim()
  if (/^[>|]/.test(raw)) {
    const following: string[] = []
    for (const line of lines.slice(lines.indexOf(match) + 1)) {
      if (line && !/^\s/.test(line)) break
      following.push(line.trim())
    }
    return following.join(' ').trim()
  }
  return raw.replace(/\s+#.*$/, '').replace(/^(['"])(.*)\1$/, '$2').trim()
}

function slugFrom(value: string) {
  const id = value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  return toolboxSlug.test(id) ? id : ''
}

export function uploadMetadata(kind: MarketplaceKind, content: string): UploadMetadata {
  if (kind === 'mcp') {
    try {
      const { slug } = parsePaste(content)
      return { slug, name: slug, summary: '' }
    } catch { return emptyMetadata } // Incomplete JSON is normal while typing.
  }
  const lines = content.trim().split(/\r?\n/)
  const end = lines.findIndex((line, i) => i > 0 && line.trim() === '---')
  const header = kind === 'plugin' ? lines : lines[0] === '---' && end > 0 ? lines.slice(1, end) : []
  const body = kind === 'skill' && header.length ? lines.slice(end + 1) : lines
  const title = kind === 'skill' ? body.find(line => /^#\s+/.test(line))?.replace(/^#\s+/, '') : ''
  const name = yamlField(header, 'name') || title || ''
  return { slug: yamlField(header, 'slug') || slugFrom(name), name,
    summary: yamlField(header, 'summary') || yamlField(header, 'description') }
}

export function uploadUrl(raw: string) {
  const url = raw.trim()
  checkText(url)
  let parsed: URL
  try { parsed = new URL(url) } catch { throw new Error('请输入完整的 HTTPS URL。') }
  if (parsed.protocol !== 'https:' || !/^https:\/\//i.test(url) || parsed.username || parsed.password || /[?#\\\s]/.test(url)) {
    throw new Error('请使用不含账号、密码、查询参数或片段的 HTTPS URL。')
  }
  return parsed.href
}

export function uploadDefinition(kind: MarketplaceKind, raw: string, fields: UploadMetadata, install: boolean) {
  if (!raw.trim()) throw new Error('请选择文件或填写定义。')
  if (new TextEncoder().encode(raw).length > MAX_SOURCE) throw new Error('定义超过 16 KiB，请缩减后重试。')
  const slug = fields.slug.trim()
  const name = fields.name.trim()
  const summary = fields.summary.trim()
  if (!toolboxSlug.test(slug)) throw new Error('标识需要 2–40 位小写字母、数字或短横线，并以字母开头。')
  if (!name) throw new Error('请填写名称。')
  checkText(name)
  checkText(summary)
  const metadata = { kind, slug, name, summary }
  if (kind === 'mcp') {
    const { server } = parsePaste(raw)
    // parsePaste rejects literal header/env values. Check ordinary strings separately
    // so names of required environment variables with empty values remain valid.
    if (server.type === 'stdio') {
      checkText([server.command, ...server.args].join('\n'))
      if (install && !localConsole()) throw new Error('stdio MCP 仅支持在本机控制台安装。')
    } else { checkText(server.url) }
    return { ...metadata, mcp: { [slug]: server } }
  }
  checkText(raw)
  const lines = raw.trim().split(/\r?\n/)
  if (kind === 'plugin') {
    if (yamlField(lines, 'apiVersion') !== 'pivot.plugin/v1' || !yamlField(lines, 'name')) {
      throw new Error('请提供含 apiVersion 和 name 的 pivot.plugin/v1 工作流清单。')
    }
    if (yamlField(lines, 'name') !== slug) throw new Error('插件标识须与 plugin.yaml 中的 name 一致。')
    return { ...metadata, plugin_yaml: raw }
  }
  if (lines[0] === '---') {
    const end = lines.findIndex((line, i) => i > 0 && line.trim() === '---')
    if (end < 0 || !lines.slice(end + 1).some(line => line.trim())) throw new Error('请补全 SKILL.md 文件头和正文。')
  }
  return { ...metadata, content: raw }
}

export async function readUploadFile(kind: MarketplaceKind, file: File) {
  const extension = { skill: /\.md$/i, mcp: /\.json$/i, plugin: /\.ya?ml$/i }
  if (!extension[kind].test(file.name)) throw new Error('文件类型不匹配。Skill 使用 .md，MCP 使用 .json，插件使用 .yaml 或 .yml。')
  if (file.size > MAX_SOURCE) throw new Error('文件超过 16 KiB，请缩减后重试。')
  try { return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()) }
  catch { throw new Error('无法读取文件，请使用 UTF-8 纯文本。') }
}
