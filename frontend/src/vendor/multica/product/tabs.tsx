/* HY4 · Multica Tabs port (packages/ui/components/ui/tabs.tsx:8-93).
 *
 * Verbatim JSX shape, data-slot / data-orientation / data-variant / data-active
 * contract and variant="line" class recipe from the donor. Pivot has no
 * @base-ui/react/tabs or class-variance-authority, so the four wrappers emit the
 * donor's own DOM with a controlled value / onValueChange (a plain React seam),
 * and tabsListVariants is the donor's cva recipe inlined for the two variants.
 * The utility classes of the recipe live in the vendored multica-utilities.css /
 * styles/multica-primitives.css / styles/multica-tokens.css; no new colors.
 *
 * The donor's <TabsPrimitive.Indicator /> is @base-ui/react's TabsIndicator,
 * which measures the active tab at runtime and sets --active-tab-* CSS vars on
 * itself (see @base-ui/react/tabs/indicator/TabsIndicator.js and
 * TabsIndicatorCssVars.js). Without that measurement the CSS variables are
 * unset and the line indicator collapses to 0x0. TabsIndicatorPort below ports
 * exactly that measurement (computed dimensions, getBoundingClientRect deltas,
 * scroll/client offsets, ResizeObserver driven rerender, hidden until layout is
 * settled); no hand-drawn underline, no new colors, no extra markup.
 */
import {
  createContext, useCallback, useContext, useEffect, useRef, useState,
  type CSSProperties, type HTMLAttributes, type ReactNode,
} from 'react'
import { cn } from '../components/cn'

export interface TabsContextValue {
  readonly value: string
  readonly onValueChange: (value: string) => void
}
const TabsContext = createContext<TabsContextValue | null>(null)

/** @base-ui/react/tabs/indicator/TabsIndicatorCssVars.js — the donor's own names. */
const indicatorVars = {
  activeTabLeft: '--active-tab-left',
  activeTabRight: '--active-tab-right',
  activeTabTop: '--active-tab-top',
  activeTabBottom: '--active-tab-bottom',
  activeTabWidth: '--active-tab-width',
  activeTabHeight: '--active-tab-height',
} as const

/** @base-ui/react/utils/getCssDimensions.js (computed width/height, offset fallback). */
function getCssDimensions(element: HTMLElement): { readonly width: number; readonly height: number } {
  const css = getComputedStyle(element)
  let width = parseFloat(css.width) || 0
  let height = parseFloat(css.height) || 0
  const offsetWidth = element.offsetWidth
  const offsetHeight = element.offsetHeight
  if (Math.round(width) !== offsetWidth || Math.round(height) !== offsetHeight) {
    width = offsetWidth
    height = offsetHeight
  }
  return { width, height }
}

/** Port of the donor's TabsIndicator measurement; keeps <span data-slot="tabs-indicator">. */
function TabsIndicatorPort({ className, ...props }: HTMLAttributes<HTMLSpanElement>) {
  const tabs = useContext(TabsContext)
  const value = tabs?.value ?? null
  const listRef = useContext(TabsListContext)
  const [, rerender] = useState(0)
  const bump = useCallback(() => rerender((n) => n + 1), [])

  // TabsListContext.registerIndicatorUpdateListener: the list's ResizeObserver
  // and the active value change both call this to recompute the measured rect.
  useEffect(() => listRef?.registerIndicatorUpdateListener(bump) ?? undefined, [listRef, bump])

  let left = 0, right = 0, top = 0, bottom = 0, width = 0, height = 0
  let isTabSelected = false
  const list = listRef?.element ?? null
  if (value != null && list != null) {
    const activeTab = list.querySelector<HTMLElement>('[data-slot="tabs-trigger"][data-active]')
    isTabSelected = true
    if (activeTab != null) {
      const tabSize = getCssDimensions(activeTab)
      const listSize = getCssDimensions(list)
      const tabRect = activeTab.getBoundingClientRect()
      const listRect = list.getBoundingClientRect()
      const scaleX = listSize.width > 0 ? listRect.width / listSize.width : 1
      const scaleY = listSize.height > 0 ? listRect.height / listSize.height : 1
      if (Math.abs(scaleX) > Number.EPSILON && Math.abs(scaleY) > Number.EPSILON) {
        left = (tabRect.left - listRect.left) / scaleX + list.scrollLeft - list.clientLeft
        top = (tabRect.top - listRect.top) / scaleY + list.scrollTop - list.clientTop
      } else {
        left = activeTab.offsetLeft
        top = activeTab.offsetTop
      }
      width = tabSize.width
      height = tabSize.height
      right = list.scrollWidth - left - width
      bottom = list.scrollHeight - top - height
    }
  }
  const displayIndicator = isTabSelected && width > 0 && height > 0
  const style: CSSProperties | undefined = isTabSelected ? {
    [indicatorVars.activeTabLeft]: `${left}px`,
    [indicatorVars.activeTabRight]: `${right}px`,
    [indicatorVars.activeTabTop]: `${top}px`,
    [indicatorVars.activeTabBottom]: `${bottom}px`,
    [indicatorVars.activeTabWidth]: `${width}px`,
    [indicatorVars.activeTabHeight]: `${height}px`,
  } as CSSProperties : undefined
  if (value == null) return null
  return (
    <span
      role="presentation"
      data-slot="tabs-indicator"
      data-active-tab={value}
      hidden={!displayIndicator}
      className={className}
      style={style}
      {...props}
    />
  )
}

/** TabsList's donor context seam: element + indicator update listeners. */
interface TabsListContextValue {
  readonly element: HTMLElement | null
  readonly registerIndicatorUpdateListener: (listener: () => void) => () => void
}
const TabsListContext = createContext<TabsListContextValue | null>(null)

export function Tabs({ className, orientation = 'horizontal', value, onValueChange, children }: HTMLAttributes<HTMLDivElement> & {
  readonly value: string
  readonly onValueChange: (value: string) => void
  readonly orientation?: 'horizontal' | 'vertical'
  readonly children?: ReactNode
}) {
  return (
    <TabsContext.Provider value={{ value, onValueChange }}>
      <div
        data-slot="tabs"
        data-orientation={orientation}
        className={cn('group/tabs flex gap-2 data-horizontal:flex-col', className)}
      >
        {children}
      </div>
    </TabsContext.Provider>
  )
}

/** tabsListVariants (tabs.tsx:26-39), default + line only. */
export function tabsListVariants(variant: 'default' | 'line' = 'default'): string {
  return cn(
    'group/tabs-list relative z-0 inline-flex w-fit items-center justify-center rounded-lg p-[3px] text-muted-foreground group-data-horizontal/tabs:h-8 group-data-vertical/tabs:h-fit group-data-vertical/tabs:flex-col data-[variant=line]:rounded-none',
    variant === 'line' ? 'gap-1 bg-transparent' : 'bg-muted',
  )
}

export function TabsList({ className, variant = 'default', children, ...props }: HTMLAttributes<HTMLDivElement> & {
  readonly variant?: 'default' | 'line'
  readonly children?: ReactNode
}) {
  const tabs = useContext(TabsContext)
  const active = tabs?.value ?? ''
  const [element, setElement] = useState<HTMLElement | null>(null)
  const listeners = useRef(new Set<() => void>())
  const registerIndicatorUpdateListener = useCallback((listener: () => void) => {
    listeners.current.add(listener)
    return () => { listeners.current.delete(listener) }
  }, [])
  const notify = useCallback(() => { for (const listener of listeners.current) listener() }, [])
  const listContext = useRef<TabsListContextValue | null>(null)
  if (listContext.current === null || listContext.current.element !== element) {
    listContext.current = { element, registerIndicatorUpdateListener }
  }

  // TabsList.js observes the list with a ResizeObserver and notifies indicator
  // listeners; the active value change must trigger the same measurement.
  useEffect(() => {
    if (!element) return undefined
    const observer = new ResizeObserver(notify)
    observer.observe(element)
    return () => observer.disconnect()
  }, [element, notify])
  useEffect(notify, [active, element, notify])

  return (
    <TabsListContext.Provider value={listContext.current}>
      <div
        ref={setElement}
        data-slot="tabs-list"
        data-variant={variant}
        className={cn(tabsListVariants(variant), className)}
        {...props}
      >
        {children}
        <TabsIndicatorPort
          className={cn(
            'pointer-events-none absolute z-0 transition-[translate,width,height] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none',
            variant === 'line'
              ? 'bg-foreground group-data-horizontal/tabs:bottom-0 group-data-horizontal/tabs:left-0 group-data-horizontal/tabs:h-0.5 group-data-horizontal/tabs:w-(--active-tab-width) group-data-horizontal/tabs:translate-x-(--active-tab-left) group-data-vertical/tabs:top-0 group-data-vertical/tabs:-right-1 group-data-vertical/tabs:h-(--active-tab-height) group-data-vertical/tabs:w-0.5 group-data-vertical/tabs:translate-y-(--active-tab-top)'
              : 'top-0 left-0 h-(--active-tab-height) w-(--active-tab-width) translate-x-(--active-tab-left) translate-y-(--active-tab-top) rounded-[calc(var(--radius)-3px)] bg-background shadow-sm dark:bg-input/60',
          )}
        />
      </div>
    </TabsListContext.Provider>
  )
}

export function TabsTrigger({ className, value, children, ...props }: HTMLAttributes<HTMLButtonElement> & {
  readonly value: string
  readonly children?: ReactNode
}) {
  const tabs = useContext(TabsContext)
  const active = tabs?.value === value
  return (
    <button
      type="button"
      data-slot="tabs-trigger"
      data-active={active ? '' : undefined}
      role="tab"
      aria-selected={active}
      onClick={() => tabs?.onValueChange(value)}
      className={cn(
        "relative z-10 inline-flex h-[calc(100%-1px)] flex-1 items-center justify-center gap-1.5 rounded-[calc(var(--radius)-3px)] border border-transparent px-1.5 py-0.5 text-body font-medium whitespace-nowrap text-muted-foreground transition-colors group-data-vertical/tabs:w-full group-data-vertical/tabs:justify-start hover:text-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-1 focus-visible:outline-ring disabled:pointer-events-none disabled:opacity-50 aria-disabled:pointer-events-none aria-disabled:opacity-50 dark:text-muted-foreground dark:hover:text-foreground [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
        'data-active:text-foreground dark:data-active:text-foreground',
        className,
      )}
      {...props}
    >
      {children}
    </button>
  )
}

export function TabsContent({ className, value, children, ...props }: HTMLAttributes<HTMLDivElement> & {
  readonly value: string
  readonly children?: ReactNode
}) {
  const tabs = useContext(TabsContext)
  return (
    <div
      data-slot="tabs-content"
      data-active-tab={value}
      role="tabpanel"
      hidden={tabs?.value !== value}
      className={cn('flex-1 text-body outline-none', className)}
      {...props}
    >
      {children}
    </div>
  )
}
