import { useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, Search, X } from 'lucide-react'
import { filterSelectOptions } from './modelOptionGroups'
import { fitAppearanceMenu, MIN_MENU_WIDTH, type AppearanceOption } from './appearanceFontControls'

export { AppearanceSlider, fitAppearanceMenu } from './appearanceFontControls'
export type { AppearanceOption } from './appearanceFontControls'

/** Vitest fake DOM cannot host createPortal well; live browser portals to body so .mc-settings-card overflow:hidden does not clip the menu. */
const PORTAL_TO_BODY = import.meta.env.MODE !== 'test'

/** A controlled picker. The focused option is a preview: arrows and Escape
 * never write a setting. An action menu has the same placement, no selection. */
export function AppearanceSelect({
  value, options, onChange, ariaLabel, listLabel, disabled, busy, placeholder,
  minMenuWidth = MIN_MENU_WIDTH, actionMenu = false, className, describedBy,
  searchable, searchPlaceholder = '搜索选项…',
}: {
  readonly value: string
  readonly options: readonly AppearanceOption[]
  readonly onChange: (value: string) => void
  readonly ariaLabel: string
  readonly listLabel?: string
  readonly minMenuWidth?: number
  readonly disabled?: boolean
  readonly busy?: boolean
  readonly placeholder?: string
  readonly actionMenu?: boolean
  readonly className?: string
  readonly describedBy?: string
  readonly searchable?: boolean
  readonly searchPlaceholder?: string
}) {
  const id = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const [active, setActive] = useState<number | null>(null)
  const [query, setQuery] = useState('')
  const [place, setPlace] = useState<ReturnType<typeof fitAppearanceMenu> | null>(null)
  const showSearch = !actionMenu && (searchable ?? options.length >= 10)
  const visibleOptions = useMemo(
    () => (showSearch ? filterSelectOptions(options, query) : options),
    [showSearch, options, query],
  )
  const selected = options.findIndex((option) => option.value === value)
  const current = options[selected]
  const open = active !== null && !busy && !disabled && options.length > 0
  const focusIndex = visibleOptions.length ? Math.min(active ?? 0, visibleOptions.length - 1) : -1
  const typed = useRef({ time: 0, text: '' })
  const close = () => {
    setActive(null)
    setQuery('')
    triggerRef.current?.focus({ preventScroll: true })
  }
  const choose = (option: AppearanceOption) => {
    close()
    if (option.value !== value || actionMenu) onChange(option.value)
  }
  const show = (last = false) => {
    if (!options.length || disabled || busy) return
    typed.current.text = ''
    setQuery('')
    setActive(selected >= 0 ? selected : last ? options.length - 1 : 0)
  }

  useLayoutEffect(() => {
    if (!open) {
      setActive(null)
      setQuery('')
      setPlace(null)
      return
    }
    const measure = (event?: Event) => {
      if (event?.target instanceof Node && menuRef.current?.contains(event.target)) return
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const viewport = window.visualViewport ?? {
        offsetTop: 0, offsetLeft: 0, width: window.innerWidth, height: window.innerHeight,
      }
      if (rect.bottom < viewport.offsetTop || rect.top > viewport.offsetTop + viewport.height) {
        setActive(null)
        return
      }
      setPlace(fitAppearanceMenu(rect, minMenuWidth, viewport))
    }
    const dismiss = (event: Event) => {
      const target = event.target as Node
      if (!triggerRef.current?.contains(target) && !menuRef.current?.contains(target)) setActive(null)
    }
    measure()
    document.addEventListener('pointerdown', dismiss, true)
    document.addEventListener('focusin', dismiss)
    window.visualViewport?.addEventListener('resize', measure)
    window.visualViewport?.addEventListener('scroll', measure)
    window.addEventListener('scroll', measure, true)
    window.addEventListener('resize', measure)
    return () => {
      document.removeEventListener('pointerdown', dismiss, true)
      document.removeEventListener('focusin', dismiss)
      window.visualViewport?.removeEventListener('resize', measure)
      window.visualViewport?.removeEventListener('scroll', measure)
      window.removeEventListener('scroll', measure, true)
      window.removeEventListener('resize', measure)
    }
  }, [open, minMenuWidth])

  useLayoutEffect(() => {
    if (!open || !place) return
    if (showSearch) {
      searchRef.current?.focus({ preventScroll: true })
      return
    }
    if (focusIndex < 0) return
    const option = menuRef.current?.querySelectorAll<HTMLButtonElement>('[data-slot="select-item"]')[focusIndex]
    option?.focus({ preventScroll: true })
    option?.scrollIntoView?.({ block: 'nearest' })
  }, [open, place, focusIndex, showSearch])

  useLayoutEffect(() => {
    if (!open || !place || !showSearch || focusIndex < 0) return
    const option = menuRef.current?.querySelectorAll<HTMLButtonElement>('[data-slot="select-item"]')[focusIndex]
    option?.scrollIntoView?.({ block: 'nearest' })
  }, [open, place, showSearch, focusIndex])

  const onMenuKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return
    const n = visibleOptions.length
    if (event.key === 'Tab') {
      close()
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      if (showSearch && query) { setQuery(''); setActive(0); return }
      close()
      return
    }
    if (showSearch && event.target === searchRef.current) {
      if (event.key === 'ArrowDown' && n) setActive((focusIndex + 1 + n) % n)
      else if (event.key === 'ArrowUp' && n) setActive((focusIndex - 1 + n) % n)
      else if (event.key === 'Enter' && focusIndex >= 0 && visibleOptions[focusIndex]) {
        choose(visibleOptions[focusIndex])
      } else return
      event.preventDefault()
      return
    }
    if (event.key === 'ArrowDown' && n) setActive((focusIndex + 1 + n) % n)
    else if (event.key === 'ArrowUp' && n) setActive((focusIndex - 1 + n) % n)
    else if (event.key === 'Home' && n) setActive(0)
    else if (event.key === 'End' && n) setActive(n - 1)
    else if (!showSearch && event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.altKey && !event.metaKey) {
      const now = Date.now()
      const prefix = (now - typed.current.time < 700 ? typed.current.text : '') + event.key.toLowerCase()
      typed.current = { time: now, text: prefix }
      const index = visibleOptions.findIndex(({ label, value }) => [label, value].some(text => text.toLowerCase().startsWith(prefix)))
      if (index >= 0) setActive(index)
    } else return
    event.preventDefault()
  }

  const menu = open && place ? (
    <div ref={menuRef} id={id} className="appearance-options" data-slot="select-content"
      data-searchable={showSearch || undefined}
      role={actionMenu ? 'menu' : 'listbox'} aria-label={listLabel ?? ariaLabel}
      onKeyDown={onMenuKey} style={{ position: 'fixed', ...place, maxHeight: Math.min(370, place.maxHeight) }}>
      {showSearch && (
        <div className="select-search" data-slot="select-search">
          <Search size={13} strokeWidth={1.8} aria-hidden="true" className="select-search__icon" />
          <input ref={searchRef} type="text" value={query} placeholder={searchPlaceholder}
            aria-label={searchPlaceholder} className="select-search__input"
            onChange={(event) => { setQuery(event.target.value); setActive(0) }} />
          {query && (
            <button type="button" className="select-search__clear" aria-label="清除搜索"
              onClick={() => { setQuery(''); setActive(0); searchRef.current?.focus({ preventScroll: true }) }}>
              <X size={12} strokeWidth={1.9} aria-hidden="true" />
            </button>
          )}
        </div>
      )}
      <div data-slot="select-list">
        {visibleOptions.length === 0 ? (
          <p className="select-empty" role="status">未找到匹配项</p>
        ) : visibleOptions.map((option, index) => {
          const isSelected = !actionMenu && option.value === value
          const isHighlighted = index === focusIndex
          return (
            <div key={option.value} data-slot="select-group" role="presentation">
              {option.group && visibleOptions[index - 1]?.group !== option.group
                ? <div data-slot="select-label" aria-hidden="true">{option.group}</div> : null}
              <button type="button" role={actionMenu ? 'menuitem' : 'option'} tabIndex={-1}
                aria-selected={actionMenu ? undefined : isSelected}
                data-highlighted={showSearch && isHighlighted ? '' : undefined}
                data-slot="select-item"
                onMouseMove={() => { if (showSearch && active !== index) setActive(index) }}
                onClick={() => choose(option)}>
                <span data-slot="select-item-text" style={{ fontFamily: option.family }}>
                  {option.icon}
                  <span className="select-item-label">{option.label}</span>
                  {option.hint ? <span className="select-hint">{option.hint}</span> : null}
                </span>
                {!actionMenu && <span data-slot="select-item-indicator" aria-hidden="true">
                  {isSelected ? <Check size={14} strokeWidth={2} /> : null}
                </span>}
              </button>
            </div>
          )
        })}
      </div>
    </div>
  ) : null

  return (
    <>
      <button ref={triggerRef} type="button" data-slot="select-trigger" data-size="sm"
        className={className ?? 'p2-select-trigger'} aria-haspopup={actionMenu ? 'menu' : 'listbox'}
        aria-expanded={open} aria-controls={open ? id : undefined}
        aria-label={current?.label ? `${ariaLabel}，${current.label}` : ariaLabel} aria-describedby={describedBy}
        title={current ? (current.value && current.value !== current.label ? `${current.label} (${current.value})` : current.label) : placeholder}
        aria-disabled={busy || undefined} aria-busy={busy || undefined}
        disabled={disabled || !options.length}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            show(event.key === 'ArrowUp')
          }
        }}
        onClick={() => open ? close() : show()}>
        <span data-slot="select-value">
          {current?.icon}
          <span className="select-trigger-label" style={{ fontFamily: current?.family }}>{current?.label ?? placeholder ?? ariaLabel}</span>
        </span>
        <ChevronDown size={14} strokeWidth={1.8} aria-hidden="true" />
      </button>
      {menu && PORTAL_TO_BODY && typeof document !== 'undefined' && document.body
        ? createPortal(menu, document.body)
        : menu}
    </>
  )
}
