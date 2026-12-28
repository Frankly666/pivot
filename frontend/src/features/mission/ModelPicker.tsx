import { Check, ChevronDown, Search, X } from 'lucide-react'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { DropdownMenu as Menu } from 'radix-ui'
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { buildModelOptions, filterSelectOptions } from '../settings/modelOptionGroups'
import { shortModelId } from './composerModels'
import './WorkerModel.css'

export interface ModelPickerOption {
  readonly value: string
  readonly label: string
  readonly group?: string
  readonly hint?: string
  readonly searchText?: string
}

export function ModelPickerMenuItem({ children, onSelect }: { readonly children: ReactNode; readonly onSelect?: () => void }) {
  return <Menu.Item onSelect={onSelect}>{children}</Menu.Item>
}

/**
 * The shared model menu. The trigger is supplied by the caller so a surface
 * can keep its own icon and status text while the menu interactions stay in
 * one place.
 */
export function ModelPickerPrimitive({
  value,
  options,
  defaultModel,
  onChange,
  trigger,
  triggerClassName = 'task-model',
  triggerLabel,
  triggerTitle,
  menuLabel,
  menuAriaLabel,
  menuDescription,
  searchLabel,
  defaultLabel = '跟随默认',
  defaultHint,
  markDefault = true,
  collisionBoundary,
  disabled,
  catalogNotice,
  emptyMessage = '模型目录未就绪',
  status,
  footer,
}: {
  readonly value: string
  readonly options: readonly ModelPickerOption[]
  readonly defaultModel?: string | null
  readonly onChange: (value: string) => void
  readonly trigger: ReactNode
  readonly triggerClassName?: string
  readonly triggerLabel: string
  readonly triggerTitle?: string
  readonly menuLabel: string
  readonly menuAriaLabel?: string
  readonly menuDescription: string
  readonly searchLabel?: string
  readonly defaultLabel?: string
  readonly defaultHint?: string
  readonly markDefault?: boolean
  readonly collisionBoundary?: string
  readonly disabled?: boolean
  /** Catalog failures are useful as the no-options message and as a status. */
  readonly catalogNotice?: string | null
  readonly emptyMessage?: string
  readonly status?: ReactNode
  readonly footer?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [triggerElement, setTriggerElement] = useState<HTMLButtonElement | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const hint = useId()
  const showSearch = options.length >= 6
  const visible = useMemo(() => showSearch ? filterSelectOptions(options, query) : options, [showSearch, options, query])

  useEffect(() => {
    if (!open) setQuery('')
    else if (showSearch) requestAnimationFrame(() => searchRef.current?.focus({ preventScroll: true }))
  }, [open, showSearch])
  useEffect(() => { if (disabled) setOpen(false) }, [disabled])

  const noQuery = !query.trim()
  const emptyText = noQuery && options.length === 0
    ? (catalogNotice || emptyMessage)
    : '未找到匹配模型'
  const boundary = collisionBoundary && triggerElement && typeof triggerElement.closest === 'function'
    ? triggerElement.closest(collisionBoundary)
    : undefined
  const menuOffset = useMemo(() => {
    if (!open || !triggerElement || typeof triggerElement.closest !== 'function') return 10
    const card = triggerElement.closest('.native-chat-composer-card, .quick-dispatch')
    if (!card || typeof card.getBoundingClientRect !== 'function' || typeof triggerElement.getBoundingClientRect !== 'function') return 10
    const gap = Math.round(triggerElement.getBoundingClientRect().top - card.getBoundingClientRect().top)
    return Math.max(10, gap + 10)
  }, [open, triggerElement])

  return <Menu.Root modal={false} open={open && !disabled} onOpenChange={setOpen}>
    <Menu.Trigger ref={setTriggerElement} type="button" className={triggerClassName} data-worker-model-trigger="" disabled={disabled}
      aria-label={triggerLabel} aria-describedby={hint} title={triggerTitle}>
      {trigger}<ChevronDown className="wm-chevron" aria-hidden size={13} strokeWidth={1.65} />
    </Menu.Trigger>
    <span id={hint} className="sr-only">{menuDescription}</span>
    <Menu.Portal>
      <Menu.Content data-worker-model-menu="" aria-label={menuAriaLabel || menuLabel} side="top" align="end" sideOffset={menuOffset}
        collisionBoundary={boundary} collisionPadding={10}
        onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}>
        <div className="wm-head"><Menu.Label>{menuLabel}</Menu.Label><p>{menuDescription}</p></div>
        {showSearch && <div className="wm-search" onKeyDown={event => {
          if (event.key === 'Escape') {
            if (query) { event.preventDefault(); event.stopPropagation(); setQuery('') }
            return
          }
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' && event.key !== 'Tab') event.stopPropagation()
        }}>
          <Search size={13} aria-hidden="true" />
          <input ref={searchRef} type="text" value={query} onChange={event => setQuery(event.target.value)} placeholder="搜索模型…" aria-label={searchLabel || `搜索${menuLabel}`} />
          {query && <button type="button" aria-label="清除搜索" onClick={() => { setQuery(''); searchRef.current?.focus({ preventScroll: true }) }}><X size={12} aria-hidden="true" /></button>}
        </div>}
        <Menu.RadioGroup value={value} onValueChange={onChange}>
          {!query.trim() && <Menu.RadioItem value="" data-value="">
            <span>{defaultLabel}{(defaultHint || defaultModel) && <small>{defaultHint || shortModelId(defaultModel!)}</small>}</span>
            <Menu.ItemIndicator><Check aria-hidden size={14} /></Menu.ItemIndicator>
          </Menu.RadioItem>}
          {!visible.length
            ? <p className="wm-empty" role="status">{emptyText}</p>
            : visible.map((item, index) => <div key={item.value}>
              {item.group && visible[index - 1]?.group !== item.group && <div className="wm-group" aria-hidden="true">{item.group}</div>}
              <Menu.RadioItem value={item.value} data-value={item.value}>
                <span className="wm-item-text"><span>{item.label}</span>{item.hint && <small>{item.hint}</small>}{markDefault && item.value === defaultModel && <small>默认</small>}</span>
                <Menu.ItemIndicator><Check aria-hidden size={14} /></Menu.ItemIndicator>
              </Menu.RadioItem>
            </div>)}
        </Menu.RadioGroup>
        {catalogNotice && options.length > 0 && <p role="status">{catalogNotice}</p>}
        {status}
        {footer && <><Menu.Separator />{footer}</>}
      </Menu.Content>
    </Menu.Portal>
  </Menu.Root>
}

/** Small, presentation-only picker shared by conversation surfaces. */
export function ModelPicker({ value, models, defaultModel, onChange, disabled, nextMessage = true, catalogNotice }: {
  readonly value: string | null
  readonly models: readonly string[]
  readonly defaultModel?: string | null
  readonly onChange: (value: string | null) => void
  readonly disabled?: boolean
  readonly nextMessage?: boolean
  readonly catalogNotice?: string | null
}) {
  const options = useMemo(() => buildModelOptions(models), [models])
  const selected = value ? shortModelId(value) : defaultModel ? shortModelId(defaultModel) : '跟随主脑默认'
  return <ModelPickerPrimitive
    value={value ?? ''}
    options={options}
    defaultModel={defaultModel}
    onChange={item => onChange(item || null)}
    trigger={<><SuperAgentMark aria-hidden size={14} strokeWidth={2.2} /><span>{selected}</span></>}
    triggerClassName="task-model daily-model-picker"
    triggerLabel={`对话模型，${selected}`}
    triggerTitle={`对话模型 · ${nextMessage ? '下一条消息生效' : selected}`}
    menuLabel="对话模型"
    menuDescription="下一条消息生效"
    defaultLabel="跟随主脑默认"
    collisionBoundary="[data-orca-chat]"
    disabled={disabled}
    catalogNotice={catalogNotice}
  />
}

