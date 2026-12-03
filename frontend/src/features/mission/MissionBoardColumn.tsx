import type { GateDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch } from '../../registry/types'
import { MissionCard } from './MissionCard'
import type { BucketSection } from './missionProjection'

export function MissionBoardColumn({
  section,
  gates,
  dispatch,
  onOpenDetail,
}: {
  readonly section: BucketSection
  readonly gates: readonly GateDto[]
  readonly dispatch: ConsoleDispatch
  readonly onOpenDetail: (item: WorkItemDto) => void
}) {
  return (
    <section className="mission-col" data-mission-section={section.bucket}>
      <header className="mission-col__head">
        <span className="mission-pulse-row__left">
          <span className="dot" data-state={section.bucket === 'completed' ? 'done' : section.bucket} />
          <span>{section.title}</span>
        </span>
        <span className="chip">{section.items.length}</span>
      </header>
      {section.items.map((item) => (
        <MissionCard
          key={item.id}
          item={item}
          gate={gates.find((g) => g.task_id === item.id && g.state === 'open')}
          dispatch={dispatch}
          onOpenDetail={onOpenDetail}
        />
      ))}
      {section.items.length === 0 ? <p className="mission-card__summary">暂无项目</p> : null}
    </section>
  )
}
