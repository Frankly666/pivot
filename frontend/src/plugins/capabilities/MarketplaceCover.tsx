import { BookOpen, Cpu, Database, Globe, LayoutPanelTop, Server, Terminal, Workflow, Wrench } from 'lucide-react'
import type { MarketplaceItem } from '../../contracts/marketplace'
import { isSafeImageSrc } from '../../ui/attachmentPreview'

const CATEGORY_ICON = {
  coding: Terminal,
  ops: Cpu,
  office: LayoutPanelTop,
  integration: Globe,
  data: Database,
  design: LayoutPanelTop,
  builtin: BookOpen,
} as const

function WireframeMotif({ category, kind }: { readonly category: string; readonly kind: string }) {
  if (kind === 'plugin') {
    return (
      <div className="mp-cover__scene mp-cover__scene--plugin" aria-hidden>
        <span className="mp-cover__plugin-node"><Workflow size={15} /></span>
        <i className="mp-cover__plugin-link" />
        <span className="mp-cover__plugin-node mp-cover__plugin-node--core"><Workflow size={19} /></span>
        <i className="mp-cover__plugin-link" />
        <span className="mp-cover__plugin-node"><Workflow size={15} /></span>
      </div>
    )
  }
  if (category === 'coding') {
    return (
      <div className="mp-cover__scene mp-cover__scene--coding" aria-hidden>
        <div className="mp-cover__win">
          <div className="mp-cover__bar"><i /><i /><i /></div>
          <div className="mp-cover__code">
            <span className="w-70" /><span className="w-45" /><span className="w-85" /><span className="w-55" />
          </div>
        </div>
      </div>
    )
  }
  if (category === 'ops') {
    return (
      <div className="mp-cover__scene mp-cover__scene--ops" aria-hidden>
        <div className="mp-cover__metrics">
          <span /><span /><span />
        </div>
        <div className="mp-cover__chart">
          <b className="h-40" /><b className="h-65" /><b className="h-50" /><b className="h-85" /><b className="h-60" /><b className="h-75" />
        </div>
      </div>
    )
  }
  if (category === 'integration') {
    return (
      <div className="mp-cover__scene mp-cover__scene--flow" aria-hidden>
        <span className="mp-cover__node" />
        <i className="mp-cover__line" />
        <span className="mp-cover__node mp-cover__node--core">{kind === 'mcp' ? <Server size={15} /> : <Globe size={15} />}</span>
        <i className="mp-cover__line" />
        <span className="mp-cover__node" />
      </div>
    )
  }
  if (category === 'data') {
    return (
      <div className="mp-cover__scene mp-cover__scene--data" aria-hidden>
        <div className="mp-cover__table">
          <span className="head" /><span /><span /><span />
        </div>
      </div>
    )
  }
  if (category === 'design') {
    return (
      <div className="mp-cover__scene mp-cover__scene--design" aria-hidden>
        <div className="mp-cover__board">
          <span className="card-a" />
          <span className="card-b" />
          <span className="card-c" />
        </div>
      </div>
    )
  }
  return (
    <div className="mp-cover__scene mp-cover__scene--doc" aria-hidden>
      <div className="mp-cover__doc">
        <span className="w-60 strong" />
        <span className="w-90" />
        <span className="w-75" />
        <span className="w-50" />
      </div>
    </div>
  )
}

export function MarketplaceCover({ item }: { readonly item: MarketplaceItem }) {
  const Icon = item.kind === 'plugin' ? Workflow : CATEGORY_ICON[item.category as keyof typeof CATEGORY_ICON] ?? (item.kind === 'mcp' ? Server : Wrench)
  const safeCover = item.cover_url && isSafeImageSrc(item.cover_url) ? item.cover_url : null
  return (
    <div className="mp-cover" data-kind={item.kind} data-category={item.category}>
      {safeCover ? (
        <img src={safeCover} alt={item.name} loading="lazy" className="mp-cover__img" />
      ) : (
        <WireframeMotif category={item.category} kind={item.kind} />
      )}
      <span className="mp-cover__badge">
        <Icon size={11} strokeWidth={1.9} aria-hidden />
        <span>{item.kind === 'mcp' ? 'MCP' : item.kind === 'plugin' ? '插件' : 'Skill'}</span>
      </span>
    </div>
  )
}
