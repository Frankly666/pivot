import BookOpen from 'kubai-icons-react/duotone/icons/book-open'
import Server from 'kubai-icons-react/duotone/icons/server'
import Workflow from 'kubai-icons-react/duotone/icons/workflow'
import { BookOpen as BookGlyph, Cpu, Database, Globe, LayoutPanelTop, Server as ServerGlyph, Terminal, Workflow as WorkflowGlyph } from 'lucide-react'
import { isSafeImageSrc } from '../../ui/attachmentPreview'
import { KubaiIcon } from '../../ui/KubaiIcon'

export interface CoverSubject {
  readonly kind: 'skill' | 'mcp' | 'plugin'
  readonly name: string
  readonly slug?: string
  readonly category?: string
  readonly cover_url?: string | null
  readonly badge?: string
}

type Motif = 'plugin' | 'coding' | 'ops' | 'integration' | 'data' | 'design' | 'doc'

function inferMotif(item: CoverSubject): Motif {
  const cat = (item.category ?? '').toLowerCase()
  if (cat === 'coding' || cat === 'ops' || cat === 'integration' || cat === 'data' || cat === 'design') return cat
  if (cat === 'office' || cat === 'builtin') return 'doc'
  const key = `${item.slug ?? ''} ${item.name}`.toLowerCase()
  if (item.kind === 'mcp') return 'integration'
  if (item.kind === 'plugin') {
    if (/code|review|diff|pr-|dev/.test(key)) return 'coding'
    if (/sync|design|ui|preview|ide/.test(key)) return 'design'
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
  doc: BookGlyph,
  plugin: WorkflowGlyph,
} as const

function WireframeMotif({ motif, kind }: { readonly motif: Motif; readonly kind: CoverSubject['kind'] }) {
  if (motif === 'plugin') {
    return (
      <div className="mp-cover__scene mp-cover__scene--plugin" aria-hidden>
        <span className="mp-cover__plugin-node"><Terminal size={13} strokeWidth={1.7} /></span>
        <i className="mp-cover__plugin-link" />
        <span className="mp-cover__plugin-node mp-cover__plugin-node--core">
          <KubaiIcon icon={Workflow} size={22} color="currentColor" aria-hidden />
        </span>
        <i className="mp-cover__plugin-link" />
        <span className="mp-cover__plugin-node"><Globe size={13} strokeWidth={1.7} /></span>
      </div>
    )
  }
  if (motif === 'coding') {
    return (
      <div className="mp-cover__scene" aria-hidden>
        <div className="mp-cover__win">
          <div className="mp-cover__bar"><i /><i /><i /></div>
          <div className="mp-cover__code">
            <span className="w-70" /><span className="w-45" /><span className="w-85" /><span className="w-55" />
          </div>
        </div>
      </div>
    )
  }
  if (motif === 'ops') {
    return (
      <div className="mp-cover__scene mp-cover__scene--ops" aria-hidden>
        <div className="mp-cover__metrics"><span /><span /><span /></div>
        <div className="mp-cover__chart">
          <b className="h-40" /><b className="h-65" /><b className="h-50" /><b className="h-85" /><b className="h-60" /><b className="h-75" />
        </div>
      </div>
    )
  }
  if (motif === 'integration') {
    const Core = kind === 'mcp' ? Server : kind === 'plugin' ? Workflow : BookOpen
    return (
      <div className="mp-cover__scene mp-cover__scene--flow" aria-hidden>
        <span className="mp-cover__node" />
        <i className="mp-cover__line" />
        <span className="mp-cover__node mp-cover__node--core">
          <KubaiIcon icon={Core} size={20} color="currentColor" aria-hidden />
        </span>
        <i className="mp-cover__line" />
        <span className="mp-cover__node" />
      </div>
    )
  }
  if (motif === 'data') {
    return (
      <div className="mp-cover__scene" aria-hidden>
        <div className="mp-cover__table"><span className="head" /><span /><span /><span /></div>
      </div>
    )
  }
  if (motif === 'design') {
    return (
      <div className="mp-cover__scene" aria-hidden>
        <div className="mp-cover__board"><span className="card-a" /><span /><span /></div>
      </div>
    )
  }
  return (
    <div className="mp-cover__scene" aria-hidden>
      <div className="mp-cover__doc">
        <span className="w-60 strong" /><span className="w-90" /><span className="w-75" /><span className="w-50" />
      </div>
    </div>
  )
}

export function MarketplaceCover({ item }: { readonly item: CoverSubject }) {
  const motif = inferMotif(item)
  const BadgeIcon = item.kind === 'plugin' ? WorkflowGlyph : item.kind === 'mcp' ? ServerGlyph : BADGE_ICON[motif]
  const label = item.badge || (item.kind === 'mcp' ? 'MCP' : item.kind === 'plugin' ? '插件' : 'Skill')
  const safeCover = item.cover_url && isSafeImageSrc(item.cover_url) ? item.cover_url : null
  return (
    <div className="mp-cover" data-kind={item.kind} data-motif={motif}>
      {safeCover ? (
        <img src={safeCover} alt={item.name} loading="lazy" referrerPolicy="no-referrer" className="mp-cover__img" />
      ) : (
        <WireframeMotif motif={motif} kind={item.kind} />
      )}
      <span className="mp-cover__badge">
        <BadgeIcon size={11} strokeWidth={1.9} aria-hidden />
        <span>{label}</span>
      </span>
    </div>
  )
}
