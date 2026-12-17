import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import type { ResolvedAppearance } from '../../lib/appearance'
import { createPortal } from 'react-dom'
import { ChevronDown, ChevronLeft, X } from 'lucide-react'
import { translate } from '@/i18n/orca-i18n-pivot'
import { type OrcaWorkerGroup } from './orcaChatAdapter'
import type { WorkerReceipt } from './orcaWorkers'
import { formatClock } from '../../lib/labels'
import { workerDockStateLabel } from './OrcaWorkerDock'

const SHEET_STYLE: CSSProperties = {
  height: 'max(80%, min(100%, calc((400px - 100%) * 1000)))',
  minHeight: 'min(320px, 100%)',
}
const TABBABLE =
  'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"]), [contenteditable="true"]'

/** `native-chat-subagent-sheet-tab.ts`: Tab / Shift+Tab wrap inside the sheet. */
function trapNativeChatSubagentSheetTab(event: React.KeyboardEvent, sheet: HTMLElement): void {
  if (event.key !== 'Tab' || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey ||
    !(event.target instanceof Node) || !sheet.contains(event.target)) return
  const items = Array.from(sheet.querySelectorAll<HTMLElement>(TABBABLE))
    .filter((element) => element.checkVisibility() && element.closest('[inert]') === null)
  const active = document.activeElement
  const first = items[0], last = items.at(-1)
  const wrapTo = !first || !last ? sheet : event.shiftKey
    ? active === first || active === sheet ? last : null
    : active === last ? first : null
  if (wrapTo) { event.preventDefault(); wrapTo.focus() }
}

/** Orca's `NativeChatSubagentSheetLayer` wraps the conversation in `contents`
 * and makes it inert while the sheet is shown; the sheet portals into the host. */
export function OrcaWorkerSheet({ scheme, groups, row, onSwitch, onClose, host }: {
  readonly scheme: ResolvedAppearance
  readonly groups: readonly OrcaWorkerGroup[]
  readonly row: WorkerReceipt
  readonly onSwitch: (id: string | null) => void
  readonly onClose: () => void
  readonly host: HTMLDivElement | null
}) {
  const sheetRef = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const [switcherOpen, setSwitcherOpen] = useState(false)
  const rows = useMemo(() => groups.flatMap((group) => [...group.rows]), [groups])
  const titleId = 'orca-subagent-sheet-title'
  useLayoutEffect(() => {
    const sheet = sheetRef.current
    const active = document.activeElement
    if (sheet && (active === null || active === document.body || !sheet.contains(active))) sheet.focus({ preventScroll: true })
  }, [row.id])
  useEffect(() => {
    if (!switcherOpen) return
    sheetRef.current?.querySelector<HTMLButtonElement>('[role=menuitemradio][aria-checked=true]')?.focus()
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !trigger.current?.parentElement?.contains(event.target)) setSwitcherOpen(false)
    }
    document.addEventListener('pointerdown', outside, true)
    return () => document.removeEventListener('pointerdown', outside, true)
  }, [switcherOpen])
  const stateLabel = workerDockStateLabel(row.state)
  if (!host) return null
  return createPortal(
    <>
      <div aria-hidden className="absolute inset-0 z-40 bg-black/35 animate-in fade-in-0 duration-[220ms] motion-reduce:animate-none" onClick={onClose} />
      <div ref={sheetRef} data-native-chat-subagent-sheet="" role="dialog" aria-modal="true"
        aria-labelledby={titleId} tabIndex={-1} data-orca-chat-portal="" data-native-chat-scheme={scheme}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing || event.defaultPrevented) return
          if (switcherOpen && ['Home', 'End', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
            const options = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]'))
            const index = options.findIndex(option => option === document.activeElement)
            const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1
              : event.key === 'ArrowUp' ? (index <= 0 ? options.length - 1 : index - 1) : (index + 1) % options.length
            event.preventDefault()
            options[next]?.focus()
            return
          }
          trapNativeChatSubagentSheetTab(event, event.currentTarget)
          if (event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing) return
          event.preventDefault()
          event.stopPropagation()
          if (switcherOpen) {
            setSwitcherOpen(false)
            trigger.current?.focus({ preventScroll: true })
          } else onClose()
        }}
        style={SHEET_STYLE}
        className="native-chat-appearance @container/subagent-sheet absolute inset-x-0 bottom-0 z-40 flex max-h-full flex-col overflow-hidden rounded-t-[14px] border-t border-chat-composer-border bg-chat-sheet [--chat-pane:var(--chat-sheet)] shadow-[0_-10px_30px_rgba(0,0,0,0.25)] outline-none animate-in slide-in-from-bottom duration-[220ms] ease-[cubic-bezier(0.2,0.8,0.2,1)] motion-reduce:animate-none">
        {/* NativeChatSubagentSheetHeader: parent, switcher, state line, Close. */}
        <div data-chat-sheet-header="" className="shrink-0">
          <div className="flex items-start gap-2 border-b border-border/60 py-2 pr-2 pl-4">
            <div className="min-w-0 flex-1">
              <div data-chat-sheet-title="" className="flex h-6 min-w-0 items-center gap-1.5 text-chat-foreground-strong">
                <button type="button" aria-label={translate('components.native-chat.subagents.mainAgent', 'Main agent')}
                  onClick={() => onSwitch(null)}
                  className="-ml-1.5 inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
                  <ChevronLeft aria-hidden className="size-3" />
                  <span>{translate('components.native-chat.subagents.mainAgent', 'Main agent')}</span>
                </button>
                <div data-chat-worker-select="" className="relative -ml-1 min-w-0 shrink">
                  <button ref={trigger} type="button" aria-haspopup="menu" aria-expanded={switcherOpen}
                    onKeyDown={event => {
                      if (!switcherOpen && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
                        event.preventDefault()
                        setSwitcherOpen(true)
                      }
                    }}
                    onClick={() => setSwitcherOpen((open) => !open)}
                    className="inline-flex h-6 min-w-0 items-center gap-1 rounded-md px-1.5 hover:bg-accent hover:text-accent-foreground">
                    <span id={titleId} className="min-w-0 truncate font-semibold">{row.name}</span>
                    <ChevronDown aria-hidden className="size-3 text-chat-foreground-faint" />
                  </button>
                  {switcherOpen ? (
                    <div role="menu" aria-label={translate('components.native-chat.subagents.path', 'Subagent path')}
                      className="absolute left-0 top-full z-50 mt-1 flex w-80 flex-col rounded-md border border-border bg-popover p-1 text-popover-foreground shadow-floating">
                      <button type="button" role="menuitemradio" aria-checked={false} onClick={() => { setSwitcherOpen(false); onSwitch(null) }}
                        className="rounded-sm px-2 py-1.5 text-left text-xs hover:bg-accent">
                        {translate('components.native-chat.subagents.mainAgent', 'Main agent')}
                      </button>
                      {rows.map((item) => (
                        <button key={item.id} type="button" role="menuitemradio" aria-checked={item.id === row.id}
                          onClick={() => { setSwitcherOpen(false); onSwitch(item.id); trigger.current?.focus({ preventScroll: true }) }}
                          style={{ paddingInlineStart: `${2 + (item.kind === 'agent' ? 0.875 : 0)}rem` }}
                          className="rounded-sm px-2 py-1.5 text-left text-xs hover:bg-accent">
                          <span className="line-clamp-2 min-w-0 flex-1 break-words">{item.name}</span>
                          <span className="shrink-0 text-xs text-muted-foreground">{workerDockStateLabel(item.state)}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
                <span className="min-w-0 shrink truncate rounded-full border border-border px-1.5 font-sans text-3xs text-chat-foreground-faint @max-[421px]/subagent-sheet:hidden">
                  {translate(`components.native-chat.workerDock.${row.kind === 'agent' ? 'agent' : 'worker'}`, row.kind)}
                </span>
              </div>
              <div aria-live="polite" className="h-4 min-w-0 truncate pl-[18px] text-xs text-chat-foreground-faint tabular-nums">
                {stateLabel}
              </div>
            </div>
            <div className="flex h-6 shrink-0 items-center gap-1">
              <button type="button" data-native-chat-subagent-sheet-close=""
                aria-label={translate('components.native-chat.subagents.close', 'Close')} onClick={onClose}
                className="inline-flex size-6 items-center justify-center rounded-md hover:bg-accent hover:text-accent-foreground">
                <X aria-hidden className="size-4" />
              </button>
            </div>
          </div>
        </div>
        <section className="worker-receipts" aria-label="节点记录" key={row.id}>
          <h3>{row.title}</h3>
          <p>{[row.agent, row.attempts && `该步骤已领取 ${row.attempts} 次`].filter(Boolean).join(' · ')}</p>
          {row.trace?.length ? <ol>
            {row.trace.map(entry => <li key={entry.id} data-worker-receipt="">
              <time dateTime={entry.at}>{formatClock(entry.at)}</time>
              <span>{entry.label}</span>
            </li>)}
          </ol> : <p>暂无匹配的节点记录</p>}
          <small>这里只列当前节点在该步骤的记录。任务结果以任务状态为准。</small>
        </section>
      </div>
    </>,
    host,
  )
}
