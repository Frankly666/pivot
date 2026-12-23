/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__workbench__WorkbenchModal.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:644 (data-act="stop")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { AlertCircle, Loader2, RefreshCw } from 'lucide-react'
import type { ConsoleDto } from '../../contracts/api'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import type { ScreenProps } from '../../registry/types'
import { CloseGlyph } from '../../ui/primitives'
import '../../styles/model-settings.css'
import './phone-workbench.css'
import './workbench-ui.css'
import ModelSettingsDrawer from './ModelSettingsDrawer'

const FOCUSABLE = 'a[href], button:not(:disabled), select:not(:disabled), input:not(:disabled), iframe, [tabindex]:not([tabindex="-1"])'
const LOAD_FAILURE = '工作台配置读取失败；总控台和模型目录不受影响。'

/** Single top-level dialog: ONE title, ONE close, ONE backdrop, ONE aria-modal.
 *  Preserve the native frame and its isolated parent controls. */
export function WorkbenchModal({
  onVerify,
  onClose,
  onOpenModelSettings,
  ...screenProps
}: ScreenProps & {
  readonly onVerify: () => Promise<ConsoleDto>
  readonly onClose: () => void
  readonly onOpenModelSettings: () => void
}) {
  const closeRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLElement>(null)
  const [consoleView, setConsoleView] = useState<ConsoleDto | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    setFailed(false)
    setConsoleView(null)
    void onVerify().then((value) => { if (active) setConsoleView(value) }).catch(() => {
      if (active) {
        setFailed(true)
        setConsoleView({ state: 'blocked', embed_url: null, open_url: null, message: LOAD_FAILURE })
      }
    })
    return () => { active = false }
  }, [onVerify, attempt])

  // One focus trap covers the settings shortcut and the iframe.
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

  // Magpie official console only recognizes light|dark; follow the resolved appearance mode.
  const embedTheme = useSyncExternalStore(
    subscribeAppearance,
    () => resolveAppearance(getAppearanceMode()),
    () => 'light' as const,
  )
  const embedUrl = consoleView?.embed_url
    ? `${consoleView.embed_url}${consoleView.embed_url.includes('?') ? '&' : '?'}theme=${embedTheme}`
    : null
  const blocked = consoleView !== null && !embedUrl
  const unconfigured = consoleView?.state === 'unconfigured'

  return (
    <div
      className="workbench-backdrop"
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <section className="workbench-dialog p2-workbench" role="dialog" aria-modal="true"
        aria-labelledby="workbench-title" aria-describedby="workbench-desc" ref={dialogRef}>
        <header className="workbench-dialog__header">
          <div>
            <h2 id="workbench-title">Magpie 工作台</h2>
            <p id="workbench-desc">修改共享 Magpie 配置会影响使用同一实例的其他 Agent。</p>
          </div>
          <button ref={closeRef} type="button" className="workbench-dialog__close" aria-label="关闭 Magpie 工作台" onClick={onClose}><CloseGlyph /></button>
        </header>

        <ModelSettingsDrawer view={screenProps.view} onOpenModelSettings={onOpenModelSettings} />

        <div className="workbench-dialog__body">
          <iframe className="workbench-dialog__frame" src={embedUrl ?? undefined} title="Magpie 官方工作台" sandbox="allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox" />
          {blocked ? (
            <div className="workbench-dialog__blocked model-settings__notice" role="note">
              <span className="p2-workbench__notice-icon" aria-hidden="true">
                {failed ? <AlertCircle size={16} /> : <AlertCircle size={16} />}
              </span>
              <strong>{unconfigured ? '工作台未配置' : '安全嵌入暂不可用'}</strong>
              <p>{consoleView?.message ?? '正在读取受信工作台配置…'}</p>
              <div className="p2-workbench__actions">
                {consoleView?.open_url ? <a className="pivot-btn" href={consoleView.open_url} target="_blank" rel="noopener noreferrer">故障兜底：独立打开官方工作台</a> : null}
                {failed && (
                  <button type="button" className="p2-workbench__retry" onClick={() => setAttempt(value => value + 1)}>
                    <RefreshCw size={16} aria-hidden="true" />重试读取
                  </button>
                )}
              </div>
            </div>
          ) : null}
          {!consoleView ? (
            <div className="workbench-dialog__blocked model-settings__notice" role="note" aria-busy="true">
              <span className="p2-workbench__notice-icon" aria-hidden="true"><Loader2 size={16} className="animate-spin" /></span>
              <strong>正在读取</strong>
              <p>正在读取受信工作台配置…</p>
            </div>
          ) : null}
        </div>

        <footer className="workbench-dialog__footer">配置供应商后，可在「设置 › 执行器与模型」刷新模型目录并切换主脑。</footer>
      </section>
    </div>
  )
}

export default WorkbenchModal
