import { Bot, Check, ChevronDown } from 'lucide-react'
import { DropdownMenu as Menu } from 'radix-ui'
import type { WorkerTemplateDto } from '../../contracts/workerTemplates'
import './WorkerModel.css'

const TIER_LABELS: Readonly<Record<string, string>> = {
  readonly: '只读',
  worktree: '改代码',
  external: '需审批',
}

export interface TemplateAssignPickerProps {
  readonly value: string
  readonly templates: readonly WorkerTemplateDto[]
  readonly disabled?: boolean
  readonly onChange: (slug: string) => void
}

/** Per-message Worker template selector in global composer: Auto or explicit template. */
export function TemplateAssignPicker({ value, templates, disabled, onChange }: TemplateAssignPickerProps) {
  const enabled = templates.filter((tpl) => tpl.enabled)
  const selected = value ? enabled.find((tpl) => tpl.slug === value) : undefined
  const boundary = typeof document !== 'undefined'
    ? document.querySelector<HTMLElement>('[data-orca-chat-panel]') ?? undefined
    : undefined

  return (
    <Menu.Root>
      <Menu.Trigger asChild>
        <button
          type="button"
          data-template-assign-trigger=""
          disabled={disabled}
          aria-label={`选择模板：${selected ? selected.name : '自动匹配'}`}
          title={selected ? `本次任务套用模板「${selected.name}」` : '本次任务由系统自动匹配 Worker 模板'}
        >
          <Bot size={13} strokeWidth={1.9} aria-hidden="true" />
          <span className="aap-label">{selected ? selected.name : '模板'}</span>
          <ChevronDown size={13} className="wm-chevron" aria-hidden="true" />
        </button>
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          data-template-assign-menu=""
          align="start"
          side="top"
          sideOffset={8}
          collisionBoundary={boundary}
          collisionPadding={12}
          aria-label="选择 Worker 模板"
        >
          <div className="wm-head">
            <span>Worker 模板</span>
            <p>仅作用于本次任务，也可键入 @模板名</p>
          </div>
          <Menu.RadioGroup value={value} onValueChange={onChange}>
            <Menu.RadioItem value="" className="aap-item">
              <span className="aap-item__main">
                <Bot size={14} strokeWidth={1.9} aria-hidden="true" />
                <span className="aap-item__text">自动匹配</span>
                <span className="aap-item__hint">按意图选预设</span>
              </span>
              {value === '' && <Check size={14} aria-hidden="true" />}
            </Menu.RadioItem>
            {enabled.length > 0 && (
              <>
                <Menu.Separator />
                <div className="wm-group">已启用</div>
                {enabled.map((tpl) => (
                  <Menu.RadioItem key={tpl.slug} value={tpl.slug} className="aap-item">
                    <span className="aap-item__main">
                      <Bot size={14} strokeWidth={1.8} aria-hidden="true" />
                      <span className="aap-item__text">{tpl.name}</span>
                      <span className="aap-item__hint">
                        {TIER_LABELS[tpl.access_tier] ?? tpl.access_tier}
                        {!tpl.readiness.ready ? ' · 需补齐' : ''}
                      </span>
                    </span>
                    {value === tpl.slug && <Check size={14} aria-hidden="true" />}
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
