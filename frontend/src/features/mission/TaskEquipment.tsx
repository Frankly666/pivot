import { useEffect, useRef, useState } from 'react'
import { ChevronRight, RotateCcw, Wrench } from 'lucide-react'
import type { KernelTransport } from '../../lib/transport'
import { CraftSelect } from '../../ui/CraftSelect'

const EQUIPMENT_OPS = [
  { value: 'default', label: '自动' },
  { value: 'add', label: '追加' },
  { value: 'remove', label: '移除' },
] as const

export function TaskEquipment({ id, transport }: { id: string; transport: KernelTransport }) {
  const [open, toggle] = useState(false)
  const [rows, update] = useState<Awaited<ReturnType<KernelTransport['taskEquipment']>>>([])
  const [loading, setLoading] = useState(false)
  const [busy, wait] = useState(false)
  const saving = useRef(false)
  const [error, failed] = useState(false)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    if (!open || saving.current) return
    const abort = new AbortController()
    setLoading(true)
    failed(false)
    void transport.taskEquipment(id, undefined, abort.signal)
      .then(data => { if (!abort.signal.aborted) update(data) })
      .catch(() => { if (!abort.signal.aborted) failed(true) })
      .finally(() => { if (!abort.signal.aborted) setLoading(false) })
    return () => abort.abort()
  }, [open, transport, id, attempt])
  return <details className="task-equipment" data-equipment-state={error ? 'error' : loading ? 'loading' : 'ready'} onToggle={e => toggle(e.currentTarget.open)}>
    <summary><Wrench size={16} aria-hidden /><span className="task-equipment__title">本卡工具与技能</span><ChevronRight size={16} aria-hidden /></summary>
    <div className="task-equipment__body">
      <small>下次派工生效</small>
      {error && <p className="task-equipment__state is-error" role="alert">
        <span>配置同步失败，请重新展开</span>
        <button type="button" disabled={busy} onClick={() => { failed(false); retry(n => n + 1) }}>
          <RotateCcw size={16} aria-hidden />重试
        </button>
      </p>}
      {loading && <p className="task-equipment__state" role="status">读取配置中…</p>}
      {!loading && !error && !rows.length && <p className="task-equipment__state" role="status">暂无可配置的工具或技能</p>}
      {!loading && rows.map(row => <div key={row.key} className="task-equipment__row"><span>{row.name}</span>
        <CraftSelect
          size="sm"
          value={row.op}
          disabled={busy}
          busy={busy}
          ariaLabel={`${row.name} 装配策略`}
          options={EQUIPMENT_OPS}
          onChange={async next => {
            saving.current = true
            wait(true)
            failed(false)
            try { update(await transport.taskEquipment(id, { key: row.key, op: next })) }
            catch { failed(true) } finally { saving.current = false; wait(false) }
          }}
        />
      </div>)}
    </div>
  </details>
}
