import { useEffect, useState } from 'react'
import type { KernelTransport } from '../../lib/transport'

export function TaskEquipment({ id, transport }: { id: string; transport: KernelTransport }) {
  const [open, toggle] = useState(false)
  const [rows, update] = useState<Awaited<ReturnType<KernelTransport['taskEquipment']>>>([])
  const [busy, wait] = useState(false)
  const [error, failed] = useState(false)
  useEffect(() => {
    if (!open) return
    const abort = new AbortController()
    failed(false)
    void transport.taskEquipment(id, undefined, abort.signal).then(update).catch(() => { if (!abort.signal.aborted) failed(true) })
    return () => abort.abort()
  }, [open, transport, id])
  return <details className="task-equipment" onToggle={e => toggle(e.currentTarget.open)}>
    <summary>本卡工具与技能</summary>
    <small>下次派工生效</small>
    {error && <p role="alert">配置同步失败，请重新展开</p>}
    {rows.map(row => <label key={row.key}>{row.name}
      <select value={row.op} disabled={busy} onChange={async e => {
        wait(true)
        failed(false)
        try { update(await transport.taskEquipment(id, { key: row.key, op: e.target.value })) }
        catch { failed(true) } finally { wait(false) }
      }}><option value="default">自动</option><option value="add">追加</option><option value="remove">移除</option></select>
    </label>)}
  </details>
}
