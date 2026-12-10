/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__workbench__WorkbenchModal.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:644 (data-act="stop")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ConsoleDto } from '../../contracts/api'
import type { ScreenProps } from '../../registry/types'
import { CloseGlyph } from '../../ui/primitives'
import ModelSettingsDrawer from './ModelSettingsDrawer'

const FOCUSABLE = 'a[href], button:not(:disabled), select:not(:disabled), input:not(:disabled), iframe, [tabindex]:not([tabindex="-1"])'

/** Single top-level dialog: ONE title, ONE close, ONE backdrop, ONE aria-modal.
 *  The complete native Magpie iframe is always mounted with an unchanged src —
 *  collapsing the Pivot2 picker never removes or reloads it. The Pivot2 picker
 *  is parent content inside this dialog, never injected into the official UI. */
export function WorkbenchModal({
  onVerify,
  onClose,
  initialPickerExpanded,
  ...screenProps
}: ScreenProps & {
  readonly onVerify: () => Promise<ConsoleDto>
  readonly onClose: () => void
  readonly initialPickerExpanded: boolean
}) {
  const closeRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLElement>(null)
  const [consoleView, setConsoleView] = useState<ConsoleDto | null>(null)
  const [pickerExpanded, setPickerExpanded] = useState(initialPickerExpanded)

  useEffect(() => {
    let active = true
    void onVerify().then((value) => { if (active) setConsoleView(value) }).catch(() => {
      if (active) setConsoleView({ state: 'blocked', embed_url: null, open_url: null, message: '工作台配置读取失败；总控台和模型目录不受影响。' })
    })
    return () => { active = false }
  }, [onVerify])

  const togglePicker = useCallback(() => setPickerExpanded((open) => !open), [])

  // The catalog lives on the server and is empty until it is read from the
  // gateway. Load it when the dialog opens so the picker shows the live Magpie
  // pool instead of an empty list; provider changes made inside the official
  // iframe still use the explicit refresh button. A gateway failure only
  // records a notice here: the console and the official iframe keep working.
  const catalogState = screenProps.view.settings?.model_catalog.state
  const refreshModels = screenProps.dispatch.refreshModels
  const attemptedRef = useRef(false)
  useEffect(() => {
    if (catalogState !== 'unverified' || attemptedRef.current) return
    attemptedRef.current = true
    void refreshModels().catch(() => undefined)
  }, [catalogState, refreshModels])

  // One dialog focus trap covering the picker AND the iframe. Return focus to
  // the external trigger is owned by AppShell (captured before opening).
  useEffect(() => {
    closeRef.current?.focus()
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onClose(); return }
      if (event.key !== 'Tab') return
      const items = dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE)
      if (!items?.length) return
      const first = items[0]
      const last = items[items.length - 1]
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
    }
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('keydown', onKeyDown, true)
      document.body.style.overflow = previousOverflow
    }
  }, [onClose])

  // Magpie official console only recognizes light|dark; all product light themes map to light.
  const embedTheme = 'light'
  const embedUrl = consoleView?.embed_url
    ? `${consoleView.embed_url}${consoleView.embed_url.includes('?') ? '&' : '?'}theme=${embedTheme}`
    : null
  const blocked = consoleView !== null && !embedUrl

  return (
    <div
      className="workbench-backdrop"
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <section className="workbench-dialog" role="dialog" aria-modal="true" aria-labelledby="workbench-title" ref={dialogRef}>
        <header className="workbench-dialog__header">
          <div><h2 id="workbench-title">Magpie 工作台</h2><p>修改共享 Magpie 配置会影响使用同一实例的其他 Agent。</p></div>
          <button ref={closeRef} type="button" className="workbench-dialog__close" aria-label="关闭 Magpie 工作台" onClick={onClose}><CloseGlyph /></button>
        </header>

        <ModelSettingsDrawer {...screenProps} expanded={pickerExpanded} onToggle={togglePicker} />

        <div className="workbench-dialog__body">
          <iframe className="workbench-dialog__frame" src={embedUrl ?? undefined} title="Magpie 官方工作台" sandbox="allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox" />
          {blocked ? (
            <div className="workbench-dialog__blocked model-settings__notice" role="note">
              <strong>{consoleView?.state === 'unconfigured' ? '工作台未配置' : '安全嵌入暂不可用'}</strong>
              <p>{consoleView?.message ?? '正在读取受信工作台配置…'}</p>
              {consoleView?.open_url ? <a className="pivot-btn" href={consoleView.open_url} target="_blank" rel="noopener noreferrer">故障兜底：独立打开官方工作台</a> : null}
            </div>
          ) : null}
          {!consoleView ? <div className="workbench-dialog__blocked model-settings__notice" role="note"><strong>正在读取</strong><p>正在读取受信工作台配置…</p></div> : null}
        </div>

        <footer className="workbench-dialog__footer">供应商配置完成后，在上方「Pivot2 主脑模型」刷新目录并保存；下一回合生效。</footer>
      </section>
    </div>
  )
}

export default WorkbenchModal
