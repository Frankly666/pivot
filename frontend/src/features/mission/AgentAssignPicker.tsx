import { Check, ChevronDown } from 'lucide-react'
import { DropdownMenu as Menu } from 'radix-ui'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import ExecutorAgentIcon from '../settings/ExecutorAgentIcon'
import { EXECUTOR_CATALOG, catalogEntry } from '../settings/executorCatalog'
import './WorkerModel.css'

export interface AgentAssignPickerProps {
  readonly value: string
  readonly readyAgents: readonly string[]
  readonly disabled?: boolean
  readonly onChange: (executorId: string) => void
}

/** Per-message Agent selector in Super Agent composer: Auto or explicit ready Agent. */
export function AgentAssignPicker({ value, readyAgents, disabled, onChange }: AgentAssignPickerProps) {
  const readySet = new Set(readyAgents)
  const selected = value ? catalogEntry(value) : undefined
  const readyEntries = EXECUTOR_CATALOG.filter((e) => readySet.has(e.id))
  const offlineEntries = EXECUTOR_CATALOG.filter((e) => !readySet.has(e.id))
  const boundary = typeof document !== 'undefined'
    ? document.querySelector<HTMLElement>('[data-orca-chat-panel]') ?? undefined
    : undefined

  return (
    <Menu.Root>
      <Menu.Trigger asChild>
        <button
          type="button"
          data-agent-assign-trigger=""
          disabled={disabled}
          aria-label={`指派 Agent：${selected ? selected.label : '自动调度'}`}
          title={selected ? `本次任务指派给 ${selected.label}` : '本次任务由系统自动调度 Agent'}
        >
          {selected
            ? <ExecutorAgentIcon executorClass={selected.id} size={14} className="worker-mark-20" />
            : <SuperAgentMark size={13} strokeWidth={2.1} aria-hidden="true" />}
          <span className="aap-label">{selected ? selected.label : '自动'}</span>
          <ChevronDown size={13} className="wm-chevron" aria-hidden="true" />
        </button>
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          data-agent-assign-menu=""
          align="start"
          side="top"
          sideOffset={8}
          collisionBoundary={boundary}
          collisionPadding={12}
          aria-label="选择执行 Agent"
        >
          <div className="wm-head">
            <span>执行 Agent</span>
            <p>仅作用于本次任务</p>
          </div>
          <Menu.RadioGroup value={value} onValueChange={onChange}>
            <Menu.RadioItem value="" className="aap-item">
              <span className="aap-item__main">
                <SuperAgentMark size={14} strokeWidth={2} aria-hidden="true" />
                <span className="aap-item__text">自动调度</span>
                <span className="aap-item__hint">按优先级选优</span>
              </span>
              {value === '' && <Check size={14} aria-hidden="true" />}
            </Menu.RadioItem>
            {readyEntries.length > 0 && (
              <>
                <Menu.Separator />
                <div className="wm-group">已就绪</div>
                {readyEntries.map((entry) => (
                  <Menu.RadioItem key={entry.id} value={entry.id} className="aap-item">
                    <span className="aap-item__main">
                      <ExecutorAgentIcon executorClass={entry.id} size={14} className="worker-mark-20" />
                      <span className="aap-item__text">{entry.label}</span>
                    </span>
                    {value === entry.id && <Check size={14} aria-hidden="true" />}
                  </Menu.RadioItem>
                ))}
              </>
            )}
            {offlineEntries.length > 0 && (
              <>
                <Menu.Separator />
                <div className="wm-group">未就绪</div>
                {offlineEntries.map((entry) => (
                  <Menu.RadioItem key={entry.id} value={entry.id} disabled className="aap-item aap-item--disabled">
                    <span className="aap-item__main">
                      <ExecutorAgentIcon executorClass={entry.id} size={14} className="worker-mark-20" />
                      <span className="aap-item__text">{entry.label}</span>
                      <span className="aap-item__hint">未安装/离线</span>
                    </span>
                  </Menu.RadioItem>
                ))}
              </>
            )}
          </Menu.RadioGroup>
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  )
}
