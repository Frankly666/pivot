import './WorkerModel.css'
import { Check, ChevronDown, Cpu } from 'lucide-react'
import { DropdownMenu as Menu } from 'radix-ui'
import { useEffect, useId, useState } from 'react'
import { shortModelId, type ComposerModelView } from './composerModels'
import { workerModels } from './workerModelPolicy'

export interface WorkerChoice {
  current: string
  saved: string
  catalog: ComposerModelView
  busy: boolean
  unavailable: boolean
  error: string
  change: (value: string) => void
  save: (value: string) => Promise<void>
}

/** Super Agent only. Picking a model and writing a lasting preference are
 * deliberately separate actions; neither changes the main conversation model. */
export function WorkerModel({ choice, offline }: { choice: WorkerChoice; offline?: boolean }) {
  const { current, saved, catalog, busy, unavailable, change, save } = choice
  const [open, setOpen] = useState(false)
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null)
  const hint = useId()
  const options = workerModels(catalog)
  const knownDefault = options.find(id => id === saved)
  const disabled = offline || busy
  useEffect(() => { if (disabled) setOpen(false) }, [disabled])

  const selected = unavailable ? '不可用' : current ? shortModelId(current) : knownDefault ? shortModelId(knownDefault) : '跟随默认'
  const scope = current ? '本次' : knownDefault ? '默认' : 'Worker'
  const reason = !options.length ? catalog.notice || '目录中没有支持的执行模型。' : null
  const saveCurrent = !unavailable && current && current !== saved
  return <Menu.Root modal={false} open={open && !disabled} onOpenChange={setOpen}>
    <Menu.Trigger ref={setTrigger} type="button" className="task-model" data-worker-model-trigger="" disabled={disabled}
      aria-label={`任务执行模型，${scope}${busy ? '保存中…' : selected}`} aria-describedby={hint} title={`Worker 模型 · ${scope}：${selected}，仅用于新建任务`}>
      <Cpu aria-hidden size={15} /><span className="worker-scope">{scope}</span>
      <span className="worker-selection">{busy ? '保存中…' : selected}</span><ChevronDown aria-hidden size={13} />
    </Menu.Trigger>
    <span id={hint} className="sr-only">仅用于新建任务</span>
    <Menu.Portal>
      <Menu.Content data-worker-model-menu="" aria-label="Worker 模型" side="top" align="end"
        sideOffset={8} collisionBoundary={trigger?.closest('[data-orca-chat-panel]')} collisionPadding={10} onKeyDown={event => {
          // A portal is still a React child of the host drawer.
          if (event.key === 'Escape') event.stopPropagation()
        }}>
        <Menu.Label>Worker 模型</Menu.Label>
        <p>仅用于本次新建任务，不改变主脑。</p>
        <Menu.RadioGroup value={current} onValueChange={change}>
          <Menu.RadioItem value="" data-value="">
            <span>跟随默认{knownDefault && <small>{shortModelId(knownDefault)}</small>}</span>
            <Menu.ItemIndicator><Check aria-hidden size={16} /></Menu.ItemIndicator>
          </Menu.RadioItem>
          {options.map(id => <Menu.RadioItem key={id} value={id} data-value={id}>
            <span>{id}</span>
            <Menu.ItemIndicator><Check aria-hidden size={16} /></Menu.ItemIndicator>
          </Menu.RadioItem>)}
        </Menu.RadioGroup>
        {reason && <p role="status">{reason}</p>}
        {saved && !knownDefault && <p role="status">已存默认模型未通过当前目录验证。</p>}
        <Menu.Separator />
        {saveCurrent ? <Menu.Item onSelect={() => void save(current)}>设为后续默认</Menu.Item>
          : saved ? <Menu.Item onSelect={() => void save('')}>清除已设默认</Menu.Item>
            : <p>选定模型后，可再次打开设为后续默认。</p>}
      </Menu.Content>
    </Menu.Portal>
  </Menu.Root>
}
