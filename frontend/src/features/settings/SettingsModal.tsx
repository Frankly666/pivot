/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__settings__SettingsModal.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:246 (data-act="open-workbench")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Registry-driven settings shell (design 3-918): left nav lists only the panes the registry really has. */
import { Suspense, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { Palette, ShieldCheck, Terminal } from 'lucide-react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { Button, CloseGlyph } from '../../ui/primitives'

const PANE_ICONS: Readonly<Record<string, typeof Palette>> = {
  appearance: Palette,
  executors: Terminal,
  safety: ShieldCheck,
}

const PANE_HINTS: Readonly<Record<string, string>> = {
  appearance: '从六套官方外观里选一套。',
  executors: '选择工具类后，本机一键写入 Magpie 并登记 worker；远程请复制配置说明。',
  safety: '控制是否继续接收新任务，以及记住的偏好。',
}

export default function SettingsModal({
  onClose,
  initialPane,
  onPaneChange,
  onOpenWorker,
  ...screenProps
}: ScreenProps & { readonly onClose: () => void; readonly initialPane?: string; readonly onPaneChange?: (pane: string) => void; readonly onOpenWorker?: () => void }) {
  const ordered = [...SETTINGS_PANES].sort((a, b) => a.order - b.order)
  const [activeId, setActiveId] = useState(() => ordered.find((p) => p.id === initialPane)?.id ?? ordered[0]?.id ?? '')
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    closeRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])
  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
  }, [activeId, onPaneChange])
  useEffect(() => {
    if (initialPane === 'executors' && onOpenWorker) onOpenWorker()
  }, [initialPane, onOpenWorker])
  const trapFocus = (event: ReactKeyboardEvent<HTMLElement>) => {
    if (event.key !== 'Tab') return
    const host = event.currentTarget
    const items = Array.from(host.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]'))
    if (!items.length) return
    const first = items[0]; const last = items[items.length - 1]
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }

  return (
    <div className="pivot-modal-backdrop" onClick={onClose}>
      <section className="settings-dialog" role="dialog" onKeyDown={trapFocus} aria-modal="true" aria-label={initialPane === 'appearance' ? '外观' : '设置'} onClick={(event) => event.stopPropagation()}>
        <nav className="settings-dialog__nav" aria-label="设置分类">
          <div className="settings-dialog__nav-head"><h2>{initialPane === 'appearance' ? '外观' : '设置'}</h2></div>
          <div className="settings-dialog__nav-list">
            {ordered.map((entry) => {
              const Icon = PANE_ICONS[entry.id] ?? Palette
              return (
                <button key={entry.id} type="button" className={`settings-nav-item ${entry.id === current?.id ? 'is-active' : ''}`} aria-current={entry.id === current?.id ? 'page' : undefined} onClick={() => {
                  if (entry.id === 'executors' && onOpenWorker) { onOpenWorker(); return }
                  setActiveId(entry.id)
                }}>
                  <Icon size={16} aria-hidden="true" /><span>{entry.title}</span>
                </button>
              )
            })}
          </div>
        </nav>
        <div className="settings-dialog__main">
          <header className="settings-dialog__head">
            <div className="settings-row__label"><b className="settings-dialog__title">{current?.title}</b><span>{current ? PANE_HINTS[current.id] : ''}</span></div>
            <Button ref={closeRef} className="settings-dialog__close" aria-label="关闭" onClick={onClose}><CloseGlyph /></Button>
          </header>
          <div className="settings-dialog__content">
            <Suspense fallback={<p className="card__summary">加载中…</p>}>{Pane ? <Pane {...screenProps} /> : null}</Suspense>
          </div>
          <footer className="settings-dialog__foot">
            <span><span className="dot" data-state="done" aria-hidden="true" />所有更改已自动保存</span>
            <button type="button" className="pivot-btn" onClick={() => setActiveId(ordered[0]?.id ?? '')}>恢复默认设置</button>
          </footer>
        </div>
      </section>
    </div>
  )
}
