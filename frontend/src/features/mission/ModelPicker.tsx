import { Check, ChevronDown, ChevronRight, Search, X } from 'lucide-react'
import { DropdownMenu as Menu } from 'radix-ui'
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  groupModelsByProvider,
  modelBrandKey,
  type ModelPickerRole,
  type OperatorModelItem,
} from '../settings/modelOptionGroups'
import { ModelBrandIcon } from '../settings/GroupedModelSelect'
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
 * Shared role-aware model menu with collapsed-by-default operator groups.
 * `super-agent` promotes Flash models first; `worker` promotes flagship smart models first.
 */
export function ModelPickerPrimitive({
  value,
  options,
  defaultModel,
  role = 'super-agent',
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
  readonly role?: ModelPickerRole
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
  readonly catalogNotice?: string | null
  readonly emptyMessage?: string
  readonly status?: ReactNode
  readonly footer?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set())
  const [triggerElement, setTriggerElement] = useState<HTMLButtonElement | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const hint = useId()
  const showSearch = options.length >= 6
  const needle = query.trim().toLowerCase()
  const searching = needle.length > 0

  const grouped = useMemo(
    () => groupModelsByProvider(options.map((o) => o.value), role),
    [options, role],
  )
  const filteredGroups = useMemo(() => {
    if (!searching) return grouped.groups
    const tokens = needle.split(/\s+/).filter(Boolean)
    return grouped.groups
      .map((group) => ({
        ...group,
        items: group.items.filter((item) => tokens.every((tok) => item.searchText.includes(tok))),
      }))
      .filter((group) => group.items.length > 0)
  }, [grouped.groups, needle, searching])

  useEffect(() => {
    if (!open) setQuery('')
    else if (showSearch) requestAnimationFrame(() => searchRef.current?.focus({ preventScroll: true }))
  }, [open, showSearch])
  useEffect(() => { if (disabled) setOpen(false) }, [disabled])

  const noQuery = !searching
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

  const toggleGroup = (id: string) => {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const renderItem = (item: OperatorModelItem, showOp = false) => (
    <Menu.RadioItem key={`${showOp ? 'rec' : 'op'}:${item.value}`} value={item.value} data-value={item.value}>
      <span className="wm-item-text">
        <ModelBrandIcon iconKey={item.iconKey} size={13} />
        <span title={item.value}>{item.label}</span>
        {item.flash && <span className="wm-flash">Flash</span>}
        {showOp && <small>{item.operatorLabel}</small>}
        {markDefault && item.value === defaultModel && <small>默认</small>}
      </span>
      <Menu.ItemIndicator><Check aria-hidden size={14} /></Menu.ItemIndicator>
    </Menu.RadioItem>
  )

  const recHeading = role === 'super-agent' ? 'Flash 推荐' : '高阶推荐'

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
          <input ref={searchRef} type="text" value={query} onChange={event => setQuery(event.target.value)} placeholder="搜索模型或运营商…" aria-label={searchLabel || `搜索${menuLabel}`} />
          {query && <button type="button" aria-label="清除搜索" onClick={() => { setQuery(''); searchRef.current?.focus({ preventScroll: true }) }}><X size={12} aria-hidden="true" /></button>}
        </div>}
        <Menu.RadioGroup value={value} onValueChange={onChange}>
          {noQuery && <Menu.RadioItem value="" data-value="">
            <span>{defaultLabel}{(defaultHint || defaultModel) && <small>{defaultHint || shortModelId(defaultModel!)}</small>}</span>
            <Menu.ItemIndicator><Check aria-hidden size={14} /></Menu.ItemIndicator>
          </Menu.RadioItem>}
          {noQuery && grouped.recommended.length > 0 && <>
            <div className="wm-group">{recHeading}</div>
            {grouped.recommended.map((item) => renderItem(item, true))}
            <Menu.Separator />
          </>}
          {!filteredGroups.length
            ? <p className="wm-empty" role="status">{emptyText}</p>
            : filteredGroups.map((group) => {
              const isOpen = searching || expanded.has(group.id)
              const hasActive = group.items.some((item) => item.value === (value || defaultModel || ''))
              return <div key={group.id} data-operator-group={group.id}>
                <button type="button" className="wm-group-btn" aria-expanded={isOpen}
                  onPointerDown={(e) => e.preventDefault()}
                  onClick={(e) => { e.preventDefault(); e.stopPropagation(); toggleGroup(group.id) }}>
                  <ModelBrandIcon iconKey={group.iconKey} size={13} />
                  <span className="wm-group-btn__name">{group.label}</span>
                  {hasActive && <span className="wm-group-btn__dot" aria-hidden="true" />}
                  <span className="wm-group-btn__count">{group.items.length}</span>
                  <ChevronRight size={12} className={`wm-group-btn__caret${isOpen ? ' is-open' : ''}`} aria-hidden="true" />
                </button>
                {isOpen && <div className="wm-group-items">{group.items.map((item) => renderItem(item, false))}</div>}
              </div>
            })}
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
  const options = useMemo(() => [...new Set(models.filter(Boolean))].map((id) => ({ value: id, label: id })), [models])
  const rawActive = value || defaultModel || ''
  const selected = value ? shortModelId(value) : defaultModel ? shortModelId(defaultModel) : '跟随主脑默认'
  return <ModelPickerPrimitive
    role="super-agent"
    value={value ?? ''}
    options={options}
    defaultModel={defaultModel}
    onChange={item => onChange(item || null)}
    trigger={<><ModelBrandIcon iconKey={rawActive ? modelBrandKey(rawActive) : null} size={14} fallbackSuperAgent /><span>{selected}</span></>}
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

