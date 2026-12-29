import { BookOpen, Cpu, Database, Globe, LayoutPanelTop, Server, Terminal, Workflow } from 'lucide-react'
import { isSafeImageSrc } from '../../ui/attachmentPreview'
import codingCover from './covers/coding.webp'
import dataCover from './covers/data.webp'
import designCover from './covers/design.webp'
import docCover from './covers/doc.webp'
import mcpCover from './covers/mcp.webp'
import opsCover from './covers/ops.webp'
import pluginCover from './covers/plugin.webp'

export interface CoverSubject {
  readonly kind: 'skill' | 'mcp' | 'plugin'
  readonly name: string
  readonly slug?: string
  readonly category?: string
  readonly cover_url?: string | null
  readonly badge?: string
}

type Motif = 'plugin' | 'coding' | 'ops' | 'integration' | 'data' | 'design' | 'doc'

const COVER_ART: Readonly<Record<Motif, string>> = {
  coding: codingCover,
  plugin: pluginCover,
  integration: mcpCover,
  ops: opsCover,
  design: designCover,
  doc: docCover,
  data: dataCover,
}

function inferMotif(item: CoverSubject): Motif {
  const cat = (item.category ?? '').toLowerCase()
  if (cat === 'coding' || cat === 'ops' || cat === 'integration' || cat === 'data' || cat === 'design') return cat
  if (cat === 'office' || cat === 'builtin') return 'doc'
  const key = `${item.slug ?? ''} ${item.name}`.toLowerCase()
  if (item.kind === 'mcp') return 'integration'
  if (item.kind === 'plugin') {
    if (/sync|design|ui|preview|ide/.test(key)) return 'design'
    if (/code|review|diff|pr-|dev/.test(key)) return 'coding'
    if (/ops|perf|triage|alert|monitor/.test(key)) return 'ops'
    if (/publish|deploy|release|flow|ship/.test(key)) return 'plugin'
    return 'doc'
  }
  if (/sql|data|metric|chart|table/.test(key)) return 'data'
  if (/ops|cvm|docker|server|deploy|log|health/.test(key)) return 'ops'
  if (/code|review|ts|js|py|git|api|kuikly|compose|lint/.test(key)) return 'coding'
  if (/ui|design|css|figma|layout|icon/.test(key)) return 'design'
  if (/http|web|fetch|sync|mcp|github|slack/.test(key)) return 'integration'
  return 'doc'
}

const BADGE_ICON = {
  coding: Terminal,
  ops: Cpu,
  integration: Globe,
  data: Database,
  design: LayoutPanelTop,
  doc: BookOpen,
  plugin: Workflow,
} as const

export function MarketplaceCover({ item }: { readonly item: CoverSubject }) {
  const motif = inferMotif(item)
  const BadgeIcon = item.kind === 'plugin' ? Workflow : item.kind === 'mcp' ? Server : BADGE_ICON[motif]
  const label = item.badge || (item.kind === 'mcp' ? 'MCP' : item.kind === 'plugin' ? '插件' : 'Skill')
  const safeCover = item.cover_url && isSafeImageSrc(item.cover_url) ? item.cover_url : null
  const src = safeCover ?? COVER_ART[motif]
  return (
    <div className="mp-cover" data-kind={item.kind} data-motif={motif}>
      <img
        src={src}
        alt={safeCover ? item.name : ''}
        aria-hidden={safeCover ? undefined : true}
        loading="lazy"
        decoding="async"
        referrerPolicy={safeCover ? 'no-referrer' : undefined}
        className="mp-cover__img"
      />
      <span className="mp-cover__scrim" aria-hidden />
      <span className="mp-cover__badge">
        <BadgeIcon size={11} strokeWidth={1.9} aria-hidden />
        <span>{label}</span>
      </span>
    </div>
  )
}
