/* HY4 · Multica Tabs port (packages/ui/components/ui/tabs.tsx:8-93).
 *
 * Verbatim JSX shape, data-slot / data-orientation / data-variant / data-active
 * contract and variant="line" class recipe from the donor. Pivot has no
 * @base-ui/react/tabs or class-variance-authority, so the four wrappers emit the
 * donor's own DOM with a controlled value / onValueChange (a plain React seam),
 * and tabsListVariants is the donor's cva recipe inlined for the two variants.
 * The utility classes of the recipe live in the vendored multica-utilities.css /
 * styles/multica-primitives.css / styles/multica-tokens.css; no new colors.
 */
import { createContext, useContext, type HTMLAttributes, type ReactNode } from 'react'
import { cn } from '../components/cn'

export interface TabsContextValue {
  readonly value: string
  readonly onValueChange: (value: string) => void
}
const TabsContext = createContext<TabsContextValue | null>(null)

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
  return (
    <div
      data-slot="tabs-list"
      data-variant={variant}
      className={cn(tabsListVariants(variant), className)}
      {...props}
    >
      {children}
      <span
        data-slot="tabs-indicator"
        data-active-tab={active}
        className={cn(
          'pointer-events-none absolute z-0 transition-[translate,width,height] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none',
          variant === 'line'
            ? 'bg-foreground group-data-horizontal/tabs:bottom-0 group-data-horizontal/tabs:left-0 group-data-horizontal/tabs:h-0.5 group-data-horizontal/tabs:w-(--active-tab-width) group-data-horizontal/tabs:translate-x-(--active-tab-left) group-data-vertical/tabs:top-0 group-data-vertical/tabs:-right-1 group-data-vertical/tabs:h-(--active-tab-height) group-data-vertical/tabs:w-0.5 group-data-vertical/tabs:translate-y-(--active-tab-top)'
            : 'top-0 left-0 h-(--active-tab-height) w-(--active-tab-width) translate-x-(--active-tab-left) translate-y-(--active-tab-top) rounded-[calc(var(--radius)-3px)] bg-background shadow-sm dark:bg-input/60',
        )}
      />
    </div>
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
