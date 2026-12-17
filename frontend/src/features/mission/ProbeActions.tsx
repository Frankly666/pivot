import { useState } from 'react'
import type { KernelTransport } from '../../lib/transport'

export function ProbeActions({ gate, transport }: { gate: string; transport: KernelTransport }) {
  const [busy, wait] = useState(false)
  const [error, fail] = useState(false)
  const [note, edit] = useState('')
  async function submit(text: string) {
    wait(true)
    fail(false)
    try { await transport.resolveGate(gate, crypto.randomUUID(), 'answer', text) }
    catch { fail(true); wait(false) }
  }
  return <fieldset aria-label="处理探针拦截" disabled={busy} className="probe-actions">
    <button onClick={() => void submit('继续执行')}>继续执行</button>
    <button className="probe-stop" onClick={() => void submit('终止该步骤，不再重派此步骤')}>终止步骤</button>
    <input aria-label="补充纠偏指令" placeholder="补充纠偏指令" value={note} onChange={e => edit(e.target.value)} maxLength={200} />
    <button disabled={!note.trim()} onClick={() => void submit('纠偏：' + note.trim())}>纠偏</button>
    {error && <small role="alert">处理失败，请重新加载</small>}
  </fieldset>
}
