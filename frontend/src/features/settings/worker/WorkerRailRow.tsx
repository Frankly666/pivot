/** Multica CollectionList row (collection-list.tsx h-9 / ROW_HEIGHT=36) + CollectionNameCell. */
import ExecutorAgentIcon from '../ExecutorAgentIcon'

interface Props {
  readonly executorClass: string
  readonly label: string
  readonly status: string
  readonly model: string
  readonly selected: boolean
  readonly active: boolean
  readonly enabled: boolean
  readonly onSelect: () => void
}

export default function WorkerCollectionRow({
  executorClass, label, status, model, selected, active, enabled, onSelect,
}: Props) {
  return (
    <button
      type="button"
      role="row"
      data-selected={selected ? 'true' : undefined}
      data-active={active ? 'true' : undefined}
      className="worker-collection__row settings-exec-layout__row"
      onClick={onSelect}
    >
      <span aria-hidden="true" />
      <span className="worker-collection__cell worker-name-cell">
        <ExecutorAgentIcon executorClass={executorClass} size={20} className="worker-mark-20" />
        <span className="worker-name-cell__label">{label}</span>
      </span>
      <span className="worker-collection__cell worker-collection__cell--muted">
        <span className={`worker-dot${enabled ? ' is-on' : ''}`} aria-hidden="true" />
        {' '}{status}
      </span>
      <span className="worker-collection__cell worker-collection__cell--muted">{model}</span>
      <span aria-hidden="true" />
      <span aria-hidden="true" />
    </button>
  )
}

/** @deprecated name kept for index export compatibility during SA-46 rework */
export { WorkerCollectionRow as WorkerRailRow }
