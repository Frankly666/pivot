import { ChevronDown, Cpu } from 'lucide-react'
import { shortModelId, type ComposerModelView } from './composerModels'

export interface WorkerChoice {
  current: string
  catalog: ComposerModelView
  busy: boolean
  change: (value: string) => void
}

export function WorkerModel({ choice }: { choice: WorkerChoice }) {
  const { current, catalog, busy, change } = choice
  const options = catalog.models.filter(m => ['workbuddy/hy4std', 'workbuddy/hy4flash'].includes(m.id))
  return <label className="task-model" title={catalog.notice || '任务执行模型偏好，持续用于后续派发'}>
    <Cpu size={13} /><span>{busy ? '保存中…' : current ? shortModelId(current) : '跟随默认'}</span><ChevronDown size={12} />
    <select aria-label="任务执行模型" value={current} disabled={busy || (!options.length && !current)} onChange={e => change(e.currentTarget.value)}>
      <option value="">跟随默认</option>
      {current && !options.some(o => o.id === current) && <option disabled value={current}>{current}</option>}
      {options.map(m => <option key={m.id} value={m.id}>{m.id}</option>)}
    </select>
  </label>
}
