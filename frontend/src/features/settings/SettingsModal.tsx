/** Registry-driven settings: only available, connected panes are exposed. */
import { Suspense, useEffect, useRef, useState } from 'react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { CloseGlyph } from '../../ui/primitives'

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
              <button key={entry.id} type="button" className={`settings-nav-item ${entry.id === current?.id ? 'is-active' : ''}`} aria-pressed={entry.id === current?.id} onClick={() => setActiveId(entry.id)}>
                {entry.title}
              </button>
            ))}
          </div>
        </nav>
        <div className="settings-dialog__main">
          <header className="settings-dialog__head">
            <h3>{current?.title}</h3>
            <button ref={closeRef} type="button" className="mission-scratchpad__close" aria-label="关闭" onClick={onClose}><CloseGlyph /></button>
          </header>
          <div className="settings-dialog__content">
            <Suspense fallback={<p className="mission-card__summary">加载中…</p>}>{Pane ? <Pane {...screenProps} /> : null}</Suspense>
          </div>
        </div>
      </section>
    </div>
  )
}
