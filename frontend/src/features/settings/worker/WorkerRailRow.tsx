/** Multica CompactRuntimeRow chrome (runtimes/components/compact-runtime-row.tsx) for worker rail. */
import type { ReactNode } from 'react'
import ExecutorAgentIcon from '../ExecutorAgentIcon'

interface Props {
  readonly executorClass: string
  readonly label: string
  readonly meta: string
  readonly selected: boolean
  readonly enabled: boolean
  readonly onSelect: () => void
}

export default function WorkerRailRow({
  executorClass, label, meta, selected, enabled, onSelect,
}: Props) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={selected}
      className={`worker-rail__row settings-exec-layout__row${selected ? ' is-selected' : ''}`}
      onClick={onSelect}
    >
      <ExecutorAgentIcon executorClass={executorClass} size={28} className="worker-icon" />
      <span className="worker-rail__row-text settings-exec-layout__row-text">
        <b>{label}</b>
        <span className="worker-rail__row-meta settings-exec-layout__row-meta">{meta}</span>
      </span>
      <span
        className={`worker-rail__dot settings-exec-layout__dot${enabled ? ' is-on' : ''}`}
        aria-label={enabled ? '已启用' : '已停用'}
      />
    </button>
  )
}

export function WorkerRailList({ children }: { readonly children: ReactNode }) {
  return <>{children}</>
}
