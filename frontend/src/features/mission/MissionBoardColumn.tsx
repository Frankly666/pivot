import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { MissionCard } from './MissionCard'
import type { BucketSection } from './missionProjection'
import type { CardDraftState } from './useCardDrafts'

const COMPLETED_RENDER_LIMIT = 20

export interface MissionBoardColumnProps {
  readonly section: BucketSection
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly drafts: Readonly<Record<string, CardDraftState>>
  readonly onDraftChange: (taskId: string, text: string) => void
  readonly onRunAction: (item: WorkItemDto, action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly resolveHref?: (href: string) => string
}

export function MissionBoardColumn({ section, gates, connected, drafts, onDraftChange, onRunAction, onOpenDetail, resolveHref }: MissionBoardColumnProps) {
  const ordered = [...section.items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
  // Only the finished column is capped; archived outcomes are few and must stay countable.
  const visible = section.bucket === 'completed' ? ordered.slice(0, COMPLETED_RENDER_LIMIT) : ordered
  const hidden = ordered.length - visible.length

  return (
    <section className={`col ${section.items.length === 0 ? 'is-empty' : ''}`} data-mission-section={section.bucket}>
      <header className="col__head">
        <span className="dot" data-state={section.bucket === 'completed' ? 'done' : section.bucket} aria-hidden="true" />
        <span>{section.title}</span>
        <span className="col__count">{section.items.length}</span>
      </header>
      <div className="col__list">
        {visible.map((item) => (
          <MissionCard
            key={item.id}
            item={item}
            gates={gates}
            connected={connected}
            draft={drafts[item.id] ?? { draft: '', pending: false, failed: null, error: null }}
            onDraftChange={(text) => onDraftChange(item.id, text)}
            onRunAction={(action, text) => onRunAction(item, action, text)}
            onOpenDetail={onOpenDetail}
            resolveHref={resolveHref}
          />
        ))}
      </div>
      {hidden > 0 ? <p className="col__more">还有 {hidden} 条已完成任务</p> : null}
      <p className="col__hint">{section.bucket === 'attention' ? '没有需要你拍板的任务' : section.bucket === 'running' ? '暂时没有后台任务' : section.bucket === 'archived' ? '没有已取消或已失败的任务' : '还没有完成的任务'}</p>
    </section>
  )
}
