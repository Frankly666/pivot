/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__MissionBoardColumn.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { MissionCard } from './MissionCard'
import type { BucketSection } from './missionProjection'
import { AnimatePresence, useReduceMotion } from './boardMotion'

const COMPLETED_RENDER_LIMIT = 20

export interface MissionBoardColumnProps {
  readonly section: BucketSection
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly onRunAction: (item: WorkItemDto, action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly onEnterWalker?: (item: WorkItemDto) => void
}

export function MissionBoardColumn({ section, gates, connected, onRunAction, onOpenDetail, onEnterWalker }: MissionBoardColumnProps) {
  const ordered = [...section.items].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
  // Only the finished column is capped; archived outcomes are few and must stay countable.
  const visible = section.bucket === 'completed' ? ordered.slice(0, COMPLETED_RENDER_LIMIT) : ordered
  const hidden = ordered.length - visible.length
  const reduce = useReduceMotion()

  return (
    <section className={`col ${section.items.length === 0 ? 'is-empty' : ''}`} data-mission-section={section.bucket}>
      <header className="col__head">
        <span className="dot" data-state={section.bucket === 'completed' ? 'done' : section.bucket} aria-hidden="true" />
        <span>{section.title}</span>
        <span className="col__count">{section.items.length}</span>
      </header>
      <div className="col__list">
        <AnimatePresence mode={reduce ? 'sync' : 'popLayout'} initial={false}>
          {visible.map((item) => (
            <MissionCard
              key={item.id}
              item={item}
              gates={gates}
              connected={connected}
              onRunAction={(action, text) => onRunAction(item, action, text)}
              onOpenDetail={onOpenDetail}
              onEnterWalker={onEnterWalker}
            />
          ))}
        </AnimatePresence>
      </div>
      {hidden > 0 ? <p className="col__more">还有 {hidden} 条已完成任务</p> : null}
      {section.items.length === 0 ? <p className="col__hint">{section.bucket === 'attention' ? '没有需要你拍板的任务' : section.bucket === 'running' ? '暂时没有后台任务' : section.bucket === 'archived' ? '没有已取消或已失败的任务' : '还没有已完成的任务'}</p> : null}
    </section>
  )
}
