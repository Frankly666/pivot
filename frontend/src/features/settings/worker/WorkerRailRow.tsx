/** Multica CollectionList row (collection-list.tsx h-9 / ROW_HEIGHT=36) + CollectionNameCell.
 * SA-84 #4: every cell is the donor gridcell (`flex min-w-0 items-center`; non-first cells add
 * `gap-1.5 whitespace-nowrap text-caption text-muted-foreground`), the name cell is the donor
 * CollectionNameCell (icon · `min-w-0 truncate font-medium` label · `flex-1` filler), an empty
 * model is the donor CollectionEmptyValue (—). The leading mark is the real LobeHub component. */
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
      aria-selected={selected}
      data-selected={selected ? 'true' : undefined}
      data-active={active ? 'true' : undefined}
      className="worker-collection__row settings-exec-layout__row"
      title={label}
      onClick={onSelect}
    >
      <span aria-hidden="true" />
      <span role="gridcell" className="worker-collection__cell worker-name-cell">
        <ExecutorAgentIcon executorClass={executorClass} size={20} className="worker-mark-20" />
        <span className="worker-name-cell__label">{label}</span>
        <span className="worker-name-cell__fill" aria-hidden="true" />
      </span>
      <span role="gridcell" className="worker-collection__cell worker-collection__cell--muted">
        <span className={`worker-dot${enabled ? ' is-on' : ''}`} aria-hidden="true" />
        <span>{status}</span>
      </span>
      <span role="gridcell" className="worker-collection__cell worker-collection__cell--muted">
        {model ? model : <span className="worker-collection__empty">—</span>}
      </span>
      <span aria-hidden="true" />
      <span aria-hidden="true" />
    </button>
  )
}

/** @deprecated name kept for index export compatibility during SA-46 rework */
export { WorkerCollectionRow as WorkerRailRow }
