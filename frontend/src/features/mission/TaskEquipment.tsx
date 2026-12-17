import { useEffect, useRef, useState } from 'react'
import { ChevronRight, Wrench } from 'lucide-react'
import type { KernelTransport } from '../../lib/transport'

export function TaskEquipment({ id, transport }: { id: string; transport: KernelTransport }) {
  const [open, toggle] = useState(false)
  const [rows, update] = useState<Awaited<ReturnType<KernelTransport['taskEquipment']>>>([])
  const [loading, setLoading] = useState(false)
  const [busy, wait] = useState(false)
  const saving = useRef(false)
  const [error, failed] = useState(false)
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
  }, [open, transport, id])
  return <details className="task-equipment" onToggle={e => toggle(e.currentTarget.open)}>
    <summary><Wrench size={15} aria-hidden />本卡工具与技能<ChevronRight size={16} aria-hidden /></summary>
    <small>下次派工生效</small>
    {error && <p role="alert">配置同步失败，请重新展开</p>}
    {loading && <p role="status">读取配置中…</p>}
    {!loading && !error && !rows.length && <p role="status">暂无可配置的工具或技能</p>}
    {!loading && rows.map(row => <label key={row.key}><span>{row.name}</span>
      <select value={row.op} disabled={busy} onChange={async e => {
        saving.current = true
        wait(true)
        failed(false)
        try { update(await transport.taskEquipment(id, { key: row.key, op: e.target.value })) }
        catch { failed(true) } finally { saving.current = false; wait(false) }
      }}><option value="default">自动</option><option value="add">追加</option><option value="remove">移除</option></select>
    </label>)}
  </details>
}
