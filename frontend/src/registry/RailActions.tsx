import { Suspense, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, ChevronUp, Ellipsis, GripVertical, ListOrdered } from 'lucide-react'
import { Preferences } from '../ui/RailIcons'
import { Dialog, DropdownMenu as Menu, Tooltip } from 'radix-ui'
import { preloadView, useViews, type RailEntry, type ScreenEntry } from './plugins'
import { useBodyFlag } from '../ui/surfaceState'
import type { MainView } from '../features/shell/MainSurface'
import { MagpieMark } from '../features/shell/MagpieMark'
import { DESKTOP_SLOTS, deviceSlot, moveSlot, PHONE_SLOTS, railOrder, useNavigation } from './navigation'
import { useRailDrag } from './useRailDrag'
import { currentRailDownload, RailDownloadStatus, type CurrentUpdateRailProjection } from './RailDownloadStatus'
import { ReleaseUpdate } from '../features/settings/ReleaseUpdate'
import { SurfacePlaceholder } from '../ui/SurfacePlaceholder'
import './navigation.css'

interface Destination {
  id: string
  title: string
  label: string
  glyph: ReactNode
  attrs: Record<string, string>
  open: () => void
}

interface RailActionsProps {
  mobile: boolean
  schedulesUnread?: number
  chatIndicator?: { readonly running: boolean; readonly unread: number; readonly tone: 'done' | 'error' }
  updateProgress?: CurrentUpdateRailProjection | null
  mainView: MainView
  screens: readonly ScreenEntry[]
  spaces: Destination[]
  onSelectScreen?: (id: string) => void
  onOpenSettings?: () => void
  onOpenMagpie?: () => void
}

export function RailActions({ mobile, schedulesUnread = 0, chatIndicator, updateProgress, mainView, screens, spaces, onSelectScreen, onOpenSettings, onOpenMagpie }: RailActionsProps) {
  const { rail } = useViews()
  const [open, setOpen] = useState(false)
  const [railHint, setRailHint] = useState<string | null>(null)
  const [panel, setPanel] = useState<RailEntry>()
  const [notice, setNotice] = useState('')
  const [draft, setDraft] = useState<string[] | null>(null)
  const opener = useRef<string | null>(null)
  const download = mobile ? null : currentRailDownload(updateProgress)
  const entries: Destination[] = [
    ...spaces,
    ...screens.flatMap(({ id, title, workspaceIcon: Icon }) => Icon ? [{
      id: 'screen:' + id, title, label: id === 'schedules' ? '定时' : title, attrs: { 'data-space': id },
      glyph: <Icon className="mc-rail__glyph" aria-hidden size={18} />, open: () => onSelectScreen?.(id),
    }] : []),
    { id: 'magpie', title: 'Magpie 官方工作台', label: 'Magpie', attrs: { 'data-rail-magpie': 'true' },
      glyph: <MagpieMark size={18} />, open: () => onOpenMagpie?.() },
    ...rail.map(entry => ({
      id: 'action:' + entry.id, title: entry.title, label: entry.id === 'feedback' ? '反馈' : entry.title,
      attrs: { 'data-action-id': entry.id, 'aria-haspopup': 'dialog' },
      glyph: <><entry.icon aria-hidden size={18} strokeWidth={1.8} className={entry.touchIcon ? 'mc-wide-glyph' : undefined} />
        {entry.touchIcon && <entry.touchIcon aria-hidden className="mc-touch-glyph" />}</>, open: () => {
        opener.current = 'action:' + entry.id
        setNotice('')
        setPanel(entry)
      },
    })),
    { id: 'settings', title: '设置', label: '设置', attrs: { 'data-rail-settings': 'true' },
      glyph: <Preferences aria-hidden size={18} />, open: () => onOpenSettings?.() },
  ]
  const active = panel ? 'action:' + panel.id : mainView === 'daily' ? 'chat' : mainView === 'board' ? 'work' : mainView
  const drag = useRailDrag(reorder)
  const pref = useNavigation(!!draft || drag.active)
  const items = railOrder(entries, pref.order, mobile)
  const split = mobile ? PHONE_SLOTS : pref.order.some(deviceSlot) ? DESKTOP_SLOTS : items.findIndex(item => item.id === 'magpie')
  const overflow = items.slice(split)
  const ids = items.map(item => item.id)
  const unreadId = useId()
  const chatStatusId = useId()
  const isTimer = (item: Destination) => item.id === 'screen:schedules'
  const isChat = (item: Destination) => item.id === 'chat'
  const unread = schedulesUnread > 0 && items.some(isTimer)
  const chatUnread = chatIndicator?.unread ?? 0
  const chatState = active !== 'chat' && chatIndicator
    ? chatUnread > 0 ? (chatIndicator.tone === 'error' ? 'error' : 'done') : chatIndicator.running ? 'running' : null
    : null
  const chatStatusText = chatState === 'error' ? (chatUnread > 1 ? `对话有 ${chatUnread} 条回复异常` : '对话回复异常，请查看')
    : chatState === 'done' ? `对话有 ${chatUnread} 条已完成的新回复` : chatState === 'running' ? '对话正在后台处理中' : ''
  const badge = (show: boolean) => unread && show
    ? { 'aria-describedby': unreadId, 'data-schedules-unread': '' } : {}
  const chatBadge = (show: boolean) => show && chatState
    ? <span className="mc-rail__chat-badge" data-state={chatState} data-pill={chatUnread > 1 ? 'true' : undefined} aria-hidden="true">
        {chatUnread > 1 ? (chatUnread > 9 ? '9+' : chatUnread) : null}
      </span> : null
  const moreDescribedBy = [unread && overflow.some(isTimer) ? unreadId : '', chatState && overflow.some(isChat) ? chatStatusId : ''].filter(Boolean).join(' ') || undefined

  function focusEntry(id: string) {
    const node = document.querySelector<HTMLButtonElement>('.mc-rail [data-rail-id="' + CSS.escape(id) + '"]')
      ?? document.querySelector<HTMLButtonElement>('.mc-rail [data-rail-more]')
    node?.focus({ preventScroll: true })
  }
  function reorder(from: number, to: number) {
    const next = moveSlot(pref.order, ids, from, to)
    if (pref.saving || next === pref.order) return
    void pref.save(next)
    requestAnimationFrame(() => focusEntry(ids[from]!))
  }
  function edit(id: string) {
    setRailHint(null)
    opener.current = id
    setDraft(pref.order)
  }
  // Closing after a resize may return focus to a different, now visible trigger.
  useEffect(() => {
    if (panel || draft || !opener.current) return
    focusEntry(opener.current)
    opener.current = null
  }, [panel, draft])
  useEffect(() => {
    if (mobile || drag.active) setRailHint(null)
    if (!mobile) setOpen(false)
  }, [mobile, drag.active])
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3000)
    return () => window.clearTimeout(timer)
  }, [notice])
  const Panel = panel?.mount
  function button(item: Destination, index: number) {
    const current = active === item.id
    const labeled = (index < split && !(mobile && item.id === 'magpie')) || isTimer(item)
    const action = !labeled && item.id.startsWith('action:')
    const iconOnly = !mobile && index < split
    const trigger = <button key={item.id} type="button" {...item.attrs} data-rail-id={item.id} data-kubai-trigger="" {...badge(isTimer(item))}
      aria-describedby={isTimer(item) && unread ? unreadId : isChat(item) && chatState ? chatStatusId : undefined}
      data-chat-state={isChat(item) && chatState ? chatState : undefined}
      className={labeled ? 'mc-rail__space' : action ? 'mc-rail__icon mc-rail__action' : 'mc-rail__icon'}
      data-active={current} aria-label={item.title} aria-current={current ? 'page' : undefined}
      title={action || iconOnly ? undefined : mobile || !labeled ? item.title : item.title + ' · 拖动排序，右键调整导航'}
      aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown Shift+F10"
      data-order-slot="" {...drag.position(index)}
      {...(!mobile ? drag.handle(index) : {})}
      onPointerEnter={() => preloadView(item.id)}
      onFocus={() => preloadView(item.id)}
      onContextMenu={event => {
        event.preventDefault()
        if (!drag.active) edit(item.id)
      }}
      onKeyDown={event => {
        if (event.shiftKey && event.key === 'F10') {
          event.preventDefault()
          edit(item.id)
        } else if (event.altKey && ['ArrowUp', 'ArrowDown'].includes(event.key)) {
          event.preventDefault()
          reorder(index, index + (event.key === 'ArrowUp' ? -1 : 1))
        }
      }}
      onClick={event => {
        if (!mobile && event.detail && drag.suppressClick.current) return
        item.open()
      }}>
      {item.glyph}{chatBadge(isChat(item))}
      {labeled ? <span className="mc-rail__space-label">{item.label}</span>
        : action ? <span aria-hidden>{item.title}</span> : <span className="mc-mobile-caption">{item.label}</span>}
    </button>
    if (!iconOnly) return trigger
    return <Tooltip.Root open={!drag.active && railHint === item.id}
      onOpenChange={next => setRailHint(current => next && !drag.active ? item.id : current === item.id ? null : current)}>
      <Tooltip.Trigger asChild>{trigger}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content side="right" sideOffset={9} collisionPadding={8}
          data-slot="tooltip-content" className="mc-rail__tooltip">
          <span>{item.label}</span>
          {isChat(item) && chatState
            ? <span className="mc-rail__tooltip-status" data-tone={chatState}>{chatState === 'running' ? '思考中' : chatState === 'error' ? '回复异常' : chatUnread > 1 ? `${chatUnread} 条新回复` : '有新回复'}</span>
            : <kbd className="mc-rail__tooltip-kbd" aria-hidden="true">Alt+↑↓</kbd>}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  }
  return <>
    <div className="mc-rail__dock">
      <Tooltip.Provider delayDuration={280} disableHoverableContent>
        <ul className="mc-rail__spaces">
          {items.slice(0, split).map((item, index) => <li key={item.id}>{button(item, index)}</li>)}
        </ul>
      </Tooltip.Provider>
      <nav className="topbar__nav" aria-label="总控台入口" hidden />
      <div className="mc-rail__footer">
        {download && <RailDownloadStatus key={download.operationId} ratio={download.ratio} />}
        {!mobile && !download && <ReleaseUpdate />}
        {!mobile ? overflow.map((item, index) => button(item, index + split)) :
          <Menu.Root modal={false} open={open} onOpenChange={setOpen}>
            <Menu.Trigger className="mc-rail__icon" data-rail-more aria-label="更多"
              data-schedules-unread={unread && overflow.some(isTimer) ? '' : undefined} aria-describedby={moreDescribedBy}
              aria-current={overflow.some(item => item.id === active) ? 'page' : undefined}>
              <Ellipsis aria-hidden size={18} />{chatBadge(overflow.some(isChat))}<span className="mc-mobile-caption">更多</span>
            </Menu.Trigger>
            <Menu.Portal>
              <Menu.Content className="mc-rail__more-menu" aria-label="更多" side="top" align="end"
                sideOffset={12} collisionPadding={12} loop
                onCloseAutoFocus={event => { if (opener.current) event.preventDefault() }}
                onKeyDown={event => { if (event.key === 'Tab') { event.preventDefault(); setOpen(false) } }}>
                {overflow.map(item => <Menu.Item key={item.id} className="mc-rail__more-link" data-kubai-trigger="" {...item.attrs} {...badge(isTimer(item))}
                  aria-describedby={isTimer(item) && unread ? unreadId : isChat(item) && chatState ? chatStatusId : undefined}
                  aria-label={item.title} aria-current={item.id === active ? 'page' : undefined} onSelect={item.open}>
                  {item.glyph}{chatBadge(isChat(item))}<span>{item.id === 'screen:schedules' ? item.title : item.label}</span>
                  {item.id === active && <Check aria-hidden size={15} />}
                </Menu.Item>)}
                <Menu.Separator className="nav-order-separator" />
                <Menu.Item className="mc-rail__more-link" onSelect={() => edit('more')}>
                  <ListOrdered aria-hidden size={17} /><span>调整顺序</span>
                </Menu.Item>
              </Menu.Content>
            </Menu.Portal>
          </Menu.Root>}
      </div>
    </div>
    {unread && <span hidden id={unreadId}>定时任务有 {schedulesUnread} 条未读提醒</span>}
    {chatState && <span hidden id={chatStatusId}>{chatStatusText}</span>}
    {draft && <OrderDialog items={railOrder(entries, draft, mobile)} preview={railOrder(entries, draft, true)}
      order={draft} local={pref.mode === 'local'}
      close={() => setDraft(null)} change={setDraft} apply={() => { void pref.save(draft); setDraft(null) }} />}
    {Panel && createPortal(<Suspense fallback={<div className="mc-rail__notice"><SurfacePlaceholder variant="pill" label={`正在打开${panel?.title ?? '面板'}…`} /></div>}>
      <Panel close={message => { setPanel(undefined); setNotice(message || '') }} />
    </Suspense>, document.body)}
    {(notice || pref.message) && createPortal(<div className="mc-rail__notice" role="status">
      {notice || pref.message}
    </div>, document.body)}
  </>
}

interface OrderDialogProps {
  items: Destination[]
  preview: Destination[]
  order: string[]
  local: boolean
  close: () => void
  change: (value: string[]) => void
  apply: () => void
}

function OrderDialog({ items, preview, order, local, close, change, apply }: OrderDialogProps) {
  useBodyFlag('modalOpen', true)
  function shift(from: number, to: number) {
    change(moveSlot(order, items.map(item => item.id), from, to))
  }
  const drag = useRailDrag(shift, { longPressMs: 120, moveThresholdPx: 4 })
  return <Dialog.Root open onOpenChange={open => { if (!open) close() }}>
    <Dialog.Portal>
      <Dialog.Overlay className="nav-order-backdrop" />
      <Dialog.Content className="nav-order" onCloseAutoFocus={event => event.preventDefault()}>
        <Dialog.Title>调整导航顺序</Dialog.Title>
        <Dialog.Description>下方预览手机底栏：前 2 项常驻底栏，其余入口收纳至「更多」。拖动或用上移、下移调整顺序<span className="nav-order-desktop-only">，右键或 Shift+F10 也可打开此面板</span>。{local && '当前仅保存到此浏览器。'}</Dialog.Description>
        <div className="nav-order-preview" aria-label="手机底栏预览" aria-live="polite">
          {preview.slice(0, PHONE_SLOTS).map(item => <span key={item.id}>{item.glyph}{item.label}</span>)}
          <span><Ellipsis size={18} aria-hidden />更多</span>
        </div>
        <div className="nav-order-list" data-order-list="">
          {items.map((item, index) => <div key={item.id} className="nav-order-row" data-order-slot=""
            {...drag.position(index)}>
            <span {...drag.handle(index)} className="nav-grip" aria-hidden><GripVertical size={17} /></span>
            {item.glyph}<span className="nav-order-name">{item.label}</span>
            <button type="button" aria-label={'上移' + item.label} disabled={!index}
              onClick={() => shift(index, index - 1)}><ChevronUp size={17} /></button>
            <button type="button" aria-label={'下移' + item.label} disabled={index === items.length - 1}
              onClick={() => shift(index, index + 1)}><ChevronDown size={17} /></button>
          </div>)}
        </div>
        <p className="nav-order-hint nav-order-desktop-only"><kbd>Alt</kbd><kbd>↑</kbd><kbd>↓</kbd> 导航上直接排序 · <kbd>Shift</kbd><kbd>F10</kbd> 打开顺序面板 · <kbd>Esc</kbd> 关闭</p>
        <p className="nav-order-hint nav-order-mobile-only">点击上下箭头即可调整显示顺序</p>
        <footer>
          <button type="button" onClick={() => change([])}>恢复默认</button>
          <Dialog.Close>取消</Dialog.Close><button type="button" onClick={apply}>完成</button>
        </footer>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}
