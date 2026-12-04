/** Registry-driven settings shell (design 3-918): left nav lists only the panes the registry really has. */
import { Suspense, useEffect, useRef, useState } from 'react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { Button, CloseGlyph } from '../../ui/primitives'

const PANE_HINTS: Readonly<Record<string, string>> = {
  appearance: '选择适合当下光线的界面。',
  safety: '控制是否继续接收新任务，以及记住的偏好。',
}

export default function SettingsModal({
  onClose,
  ...screenProps
}: ScreenProps & { readonly onClose: () => void }) {
  const ordered = [...SETTINGS_PANES].sort((a, b) => a.order - b.order)
  const [activeId, setActiveId] = useState(ordered[0]?.id ?? '')
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    closeRef.current?.focus()
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  return (
    <div className="pivot-modal-backdrop" onClick={onClose}>
      <section className="settings-dialog" role="dialog" aria-modal="true" aria-label="设置" onClick={(event) => event.stopPropagation()}>
        <nav className="settings-dialog__nav" aria-label="设置分类">
          <div className="settings-dialog__nav-head"><h2>设置</h2></div>
          <div className="settings-dialog__nav-list">
            {ordered.map((entry) => (
              <button key={entry.id} type="button" className={`settings-nav-item ${entry.id === current?.id ? 'is-active' : ''}`} aria-current={entry.id === current?.id ? 'page' : undefined} onClick={() => setActiveId(entry.id)}>
                {entry.title}
              </button>
            ))}
          </div>
        </nav>
        <div className="settings-dialog__main">
          <header className="settings-dialog__head">
            <div className="settings-row__label"><b className="settings-dialog__title">{current?.title}</b><span>{current ? PANE_HINTS[current.id] : ''}</span></div>
            <Button ref={closeRef} aria-label="关闭" onClick={onClose}><CloseGlyph /></Button>
          </header>
          <div className="settings-dialog__content">
            <Suspense fallback={<p className="card__summary">加载中…</p>}>{Pane ? <Pane {...screenProps} /> : null}</Suspense>
          </div>
          <footer className="settings-dialog__foot">
            <span><span className="dot" data-state="done" aria-hidden="true" />所有更改即时生效</span>
            <span>个人工作空间</span>
          </footer>
        </div>
      </section>
    </div>
  )
}
