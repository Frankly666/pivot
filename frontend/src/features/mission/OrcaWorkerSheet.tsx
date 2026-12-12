import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown, ChevronLeft, X } from 'lucide-react'
import { translate } from '@/i18n/orca-i18n-pivot'
import { type OrcaWorkerGroup, type OrcaWorkerRow } from './orcaChatAdapter'
import { NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS, useOrcaDisclosures, OrcaReasoningRow, OrcaToolRun, groupRuns } from './OrcaRows'
import { OrcaMessageRow } from './OrcaMessageRow'
import { workerDockStateLabel, shortTimeAgo } from './OrcaWorkerDock'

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
export function OrcaWorkerSheet({ groups, row, onSwitch, onClose, host }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly row: OrcaWorkerRow
  readonly onSwitch: (id: string | null) => void
  readonly onClose: () => void
  readonly host: HTMLDivElement | null
}) {
  const sheetRef = useRef<HTMLDivElement>(null)
  const [switcherOpen, setSwitcherOpen] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000)
    return () => clearInterval(timer)
  }, [])
  const rows = useMemo(() => groups.flatMap((group) => [...group.rows]), [groups])
  const titleId = 'orca-subagent-sheet-title'
  useLayoutEffect(() => {
    const sheet = sheetRef.current
    const active = document.activeElement
    if (sheet && (active === null || active === document.body || !sheet.contains(active))) sheet.focus({ preventScroll: true })
  }, [row.id])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { if (switcherOpen) setSwitcherOpen(false); else onClose() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, switcherOpen])
  const disclosures = useOrcaDisclosures(`sheet:${row.id}`)
  const messages = row.transcript ?? []
  const transcriptRows = groupRuns(messages)
  const stateLabel = workerDockStateLabel(row.state)
  if (!host) return null
  return createPortal(
    <>
      <div aria-hidden className="absolute inset-0 z-40 bg-black/35 animate-in fade-in-0 duration-[220ms] motion-reduce:animate-none" onClick={onClose} />
      <div ref={sheetRef} data-native-chat-subagent-sheet="" role="dialog" aria-modal="true"
        aria-labelledby={titleId} tabIndex={-1} data-orca-chat-portal=""
        onKeyDown={(event) => {
          trapNativeChatSubagentSheetTab(event, event.currentTarget)
          if (event.key === 'Escape' && !switcherOpen) { event.preventDefault(); onClose() }
        }}
        style={SHEET_STYLE}
        className="@container/subagent-sheet absolute inset-x-0 bottom-0 z-40 flex max-h-full flex-col overflow-hidden rounded-t-[14px] border-t border-chat-composer-border bg-chat-sheet [--chat-pane:var(--chat-sheet)] shadow-[0_-10px_30px_rgba(0,0,0,0.25)] outline-none animate-in slide-in-from-bottom duration-[220ms] ease-[cubic-bezier(0.2,0.8,0.2,1)] motion-reduce:animate-none">
        {/* NativeChatSubagentSheetHeader: parent, switcher, state line, Close. */}
        <div className="shrink-0">
          <div className="flex items-start gap-2 border-b border-border/60 py-2 pr-2 pl-4">
            <div className="min-w-0 flex-1">
              <div className="flex h-6 min-w-0 items-center gap-1.5 text-chat-foreground-strong">
                <button type="button" aria-label={translate('components.native-chat.subagents.mainAgent', 'Main agent')}
                  onClick={() => onSwitch(null)}
                  className="-ml-1.5 inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
                  <ChevronLeft aria-hidden className="size-3" />
                  <span>{translate('components.native-chat.subagents.mainAgent', 'Main agent')}</span>
                </button>
                <div className="relative -ml-1 min-w-0 shrink">
                  <button type="button" aria-haspopup="menu" aria-expanded={switcherOpen}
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
                          onClick={() => { setSwitcherOpen(false); onSwitch(item.id) }}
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
                {stateLabel}{row.changedAt ? ` · ${shortTimeAgo(row.changedAt, now)}` : ''}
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
        {/* NativeChatSubagentViewBar: chain back to the main agent. */}
        <div className="shrink-0 border-b border-border/60 bg-chat-pane px-3 sm:px-4">
          <nav aria-label={translate('components.native-chat.subagents.path', 'Subagent path')}
            className="mx-auto flex h-10 w-full max-w-(--chat-content-max-width) min-w-0 items-center gap-1 px-[5px] text-chat-foreground-strong">
            <button type="button" onClick={() => onSwitch(null)}
              className="-ml-1.5 inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
              <ChevronLeft aria-hidden className="size-3" />
              {translate('components.native-chat.subagents.mainAgent', 'Main agent')}
            </button>
            <span aria-hidden className="shrink-0 text-xs text-chat-foreground-faint">/</span>
            <span className="min-w-0 truncate">{row.name}</span>
          </nav>
        </div>
        {/* NativeChatSubagentTranscripts: the sheet's own NativeChatMessageList. */}
        <div className="scrollbar-sleek min-h-0 flex-1 overflow-y-auto overflow-x-clip px-4 py-3">
          <div className={NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS}>
            {transcriptRows.length === 0 ? (
              <p className="text-xs text-chat-foreground-faint">{translate('components.native-chat.subagents.noSteps', 'No steps yet')}</p>
            ) : transcriptRows.map((item) => {
              if (item.kind === 'run') {
                const disclosure = { open: disclosures.read(`sheet-run:${item.id}`) ?? false, setOpen: (next: boolean) => disclosures.write(`sheet-run:${item.id}`, next) }
                return <OrcaToolRun key={item.id} calls={item.calls} disclosure={disclosure} />
              }
              if (item.kind === 'roster') return null
              if (item.message.role === 'reasoning') {
                const disclosure = { open: disclosures.read(`sheet-reasoning:${item.id}`) ?? false, setOpen: (next: boolean) => disclosures.write(`sheet-reasoning:${item.id}`, next) }
                return <OrcaReasoningRow key={item.id} message={item.message} disclosure={disclosure} />
              }
              return <OrcaMessageRow key={item.id} message={item.message} />
            })}
          </div>
        </div>
      </div>
    </>,
    host,
  )
}
