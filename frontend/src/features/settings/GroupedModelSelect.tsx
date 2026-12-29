import { useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, ChevronRight, Cpu, Search, X } from 'lucide-react'
import { LOBE_MARKS } from '../../vendor/lobe-icons/index'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { computeFloatingPosition, listenOutsideScrollDismiss } from '../../ui/floatingCollision'
import { OverlayScrollbar } from '../../ui/OverlayScrollbar'
import {
  groupModelsByProvider,
  isFlashModel,
  modelBrandKey,
  type ModelPickerRole,
  type OperatorModelItem,
} from './modelOptionGroups'
import './groupedModelSelect.css'

export function ModelBrandIcon({ iconKey, size = 14, fallbackSuperAgent = false, fallbackCpu = false }: {
  readonly iconKey?: 'claude-code' | 'codex' | 'gemini' | null
  readonly size?: number
  readonly fallbackSuperAgent?: boolean
  readonly fallbackCpu?: boolean
}) {
  const Brand = iconKey ? LOBE_MARKS[iconKey] : undefined
  if (Brand) return <span className="gms-brand" style={{ width: size, height: size }} aria-hidden="true"><Brand size={size} aria-hidden="true" /></span>
  if (fallbackCpu) return <Cpu size={size} strokeWidth={1.8} aria-hidden="true" />
  return fallbackSuperAgent ? <SuperAgentMark size={size} strokeWidth={2} aria-hidden="true" /> : null
}

/**
 * Custom dark/light model selector grouped by true model operator.
 * - `super-agent`: Flash models surface first; `worker`: flagship smart models first.
 * - All operator groups stay collapsed by default until expanded (or matched by search).
 */
export function GroupedModelSelect({
  id,
  value,
  models,
  role = 'super-agent',
  ariaLabel,
  placeholder = '请选择模型…',
  disabled,
  onChange,
  className,
}: {
  readonly id?: string
  readonly value: string
  readonly models: readonly string[]
  readonly role?: ModelPickerRole
  readonly ariaLabel: string
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly onChange: (value: string) => void
  readonly className?: string
}) {
  const listId = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set())
  const [pos, setPos] = useState<{ left: number; top: number; width: number; maxHeight: number; ox: string; oy: string } | null>(null)
  const [portalHost, setPortalHost] = useState<HTMLElement | null>(null)

  const grouped = useMemo(() => groupModelsByProvider(models, role), [models, role])
  const needle = query.trim().toLowerCase()
  const searching = needle.length > 0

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

  const selectedItem = useMemo(() => {
    if (!value) return null
    for (const group of grouped.groups) {
      const hit = group.items.find((item) => item.value === value)
      if (hit) return hit
    }
    return null
  }, [grouped.groups, value])

  const close = (restoreFocus = true) => {
    setOpen(false)
    setQuery('')
    if (restoreFocus) triggerRef.current?.focus({ preventScroll: true })
  }

  useLayoutEffect(() => {
    if (!open) return
    setPortalHost(triggerRef.current?.closest('dialog') ?? (typeof document !== 'undefined' ? document.body : null))
    const measure = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const width = Math.min(Math.max(rect.width, 290), 380, window.innerWidth - 32)
      const placed = computeFloatingPosition({
        trigger: rect,
        floating: { width, height: 390 },
        viewport: { width: window.innerWidth, height: window.innerHeight },
        placement: 'bottom-start',
        inset: 16,
        gap: 8,
      })
      setPos({
        left: placed.left,
        top: placed.top,
        width,
        maxHeight: Math.max(180, Math.min(440, placed.maxHeight)),
        ox: placed.originX,
        oy: placed.originY,
      })
    }
    measure()
    const onPointer = (event: Event) => {
      const target = event.target as Node
      if (!triggerRef.current?.contains(target) && !panelRef.current?.contains(target)) {
        close(false)
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      if (query) {
        setQuery('')
        searchRef.current?.focus({ preventScroll: true })
        return
      }
      close(true)
    }
    const stopScroll = listenOutsideScrollDismiss(panelRef.current, () => close(false), triggerRef.current)
    document.addEventListener('pointerdown', onPointer, true)
    document.addEventListener('keydown', onKey, true)
    window.addEventListener('resize', measure)
    requestAnimationFrame(() => searchRef.current?.focus({ preventScroll: true }))
    return () => {
      stopScroll()
      document.removeEventListener('pointerdown', onPointer, true)
      document.removeEventListener('keydown', onKey, true)
      window.removeEventListener('resize', measure)
    }
  }, [open, query])

  const toggleGroup = (groupId: string) => {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(groupId)) next.delete(groupId)
      else next.add(groupId)
      return next
    })
  }

  const pick = (nextValue: string) => {
    onChange(nextValue)
    close(true)
  }

  const renderOption = (item: OperatorModelItem, showOperator = false) => {
    const selected = item.value === value
    return (
      <button
        key={`${showOperator ? 'rec' : 'op'}:${item.value}`}
        type="button"
        role="option"
        aria-selected={selected}
        className="gms-option"
        onClick={() => pick(item.value)}
      >
        <ModelBrandIcon iconKey={item.iconKey} size={14} />
        <span className="gms-option__label" title={item.value}>{item.label}</span>
        {item.flash && <span className="gms-badge gms-badge--flash">Flash</span>}
        {showOperator && <span className="gms-option__op">{item.operatorLabel}</span>}
        {selected && <Check size={13} className="gms-option__check" aria-hidden="true" />}
      </button>
    )
  }

  const recHeading = role === 'super-agent' ? 'Flash 推荐 · 主脑首选' : '主力高阶 · Worker 推荐'
  const triggerLabel = selectedItem ? selectedItem.label : (value || placeholder)
  const triggerFlash = Boolean(value && isFlashModel(value))
  const triggerBrand = value ? modelBrandKey(value) : null

  const popover = open && pos ? (
    <div ref={panelRef} id={listId} className="gms-popover" role="listbox" aria-label={ariaLabel}
      style={{ left: pos.left, top: pos.top, width: pos.width, maxHeight: pos.maxHeight, '--gms-ox': pos.ox, '--gms-oy': pos.oy } as CSSProperties}>
      <div className="gms-search">
        <Search size={13} aria-hidden="true" />
        <input ref={searchRef} type="text" value={query} placeholder="搜索模型或运营商…" aria-label={`搜索${ariaLabel}`}
          onChange={(e) => setQuery(e.currentTarget.value)} />
        {query && (
          <button type="button" className="gms-search__clear" aria-label="清除搜索"
            onClick={() => { setQuery(''); searchRef.current?.focus({ preventScroll: true }) }}>
            <X size={12} aria-hidden="true" />
          </button>
        )}
      </div>
      <div className="gms-scroll-host">
        <div ref={scrollRef} className="gms-list">
          {!searching && grouped.recommended.length > 0 && <>
            <p className="gms-section-title">{recHeading}</p>
            {grouped.recommended.map((item) => renderOption(item, true))}
            <div className="gms-divider" role="separator" />
          </>}
          {!searching && <p className="gms-section-title">按运营商浏览</p>}
          {filteredGroups.length === 0 ? <p className="gms-empty" role="status">未找到匹配的模型或运营商</p> : filteredGroups.map((group) => {
            const isOpen = searching || expanded.has(group.id)
            const hasSelected = Boolean(selectedItem && selectedItem.operatorId === group.id)
            return (
              <div className="gms-group" key={group.id} data-operator-group={group.id}>
                <button type="button" className="gms-group__head" aria-expanded={isOpen} onClick={() => toggleGroup(group.id)}>
                  <ModelBrandIcon iconKey={group.iconKey} size={14} />
                  <span className="gms-group__name">{group.label}</span>
                  {hasSelected && <span className="gms-group__dot" aria-label="包含当前模型" />}
                  <span className="gms-group__count">{group.items.length}</span>
                  <ChevronRight size={13} className={`gms-group__caret${isOpen ? ' is-open' : ''}`} aria-hidden="true" />
                </button>
                {isOpen && <div className="gms-group__items">{group.items.map((item) => renderOption(item, false))}</div>}
              </div>
            )
          })}
        </div>
        <OverlayScrollbar scrollRef={scrollRef} menuMode />
      </div>
    </div>
  ) : null

  return (
    <div className={`gms-wrap${className ? ` ${className}` : ''}`} data-grouped-model-select="" data-role={role}>
      <button
        ref={triggerRef}
        type="button"
        className="gms-trigger"
        aria-label={ariaLabel}
        disabled={disabled || !models.length}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => setOpen((v) => !v)}
      >
        <ModelBrandIcon iconKey={triggerBrand} size={14} fallbackSuperAgent={Boolean(value)} />
        <span className={`gms-trigger__label${value ? '' : ' is-placeholder'}`}>{triggerLabel}</span>
        {triggerFlash && <span className="gms-badge gms-badge--flash">Flash</span>}
        <ChevronDown size={14} className="gms-trigger__chevron" aria-hidden="true" />
      </button>
      {id && (
        <select
          id={id}
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.currentTarget.value)}
        >
          <option value="">{placeholder}</option>
          {models.map((modelId) => <option key={modelId} value={modelId}>{modelId}</option>)}
        </select>
      )}
      {popover && portalHost && import.meta.env.MODE !== 'test'
        ? createPortal(popover, portalHost)
        : popover}
    </div>
  )
}
