/** SA-45 / SA-46 · the shell's main content area: board / settings dialog / in-shell worker page.
 * Split out of AppShell (shape budget: one file ≤ 300 non-empty lines). AppShell still owns the
 * state machine and every handler; this file only renders what `mainView` names.
 * Registry-driven like AppShell: hosts come from registry/settings, never from features/* (F2).
 * Multica provenance: dashboard-layout.tsx AppShellCard (card + page), settings-layout.tsx
 * (settings), collection-page.tsx (in-shell CollectionPage). Settings is a dialog layered over the
 * board (McDialogOverlay / McDialogContent from ui/multica-primitives), not a page replacement.
 */
import { Suspense, useEffect, useState, type ComponentType, type LazyExoticComponent } from 'react'
import type { CardActionRequest, ConsoleDto } from '../../contracts/api'
import type { ThemeMode } from '../../lib/prefs'
import type { ConsoleState } from '../../lib/store'
import { SettingsModalHost, WorkerSurfaceHost } from '../../registry/settings'
import type { ConsoleDispatch, MissionViewControls, ScreenProps, ShellChrome } from '../../registry/types'
import { McDialogContent, McDialogOverlay } from '../../ui/multica-primitives'

/** Main content area: board (default) / SA-45 settings dialog / SA-46 in-shell worker page /
 * User 20:18 Magpie native page (the whole area right of the rail becomes the official iframe). */
export type MainView = 'board' | 'settings' | 'worker' | 'magpie'

interface MainSurfaceProps {
  /** Board or worker page underneath; `settings` adds the dialog on top of the board. */
  readonly mainView: MainView
  /** User 20:18 · official Magpie embed from `GET /api/v1/user/workbench` (same
   * verification the WorkbenchModal iframe uses), owned by AppShell's transport. */
  readonly onVerifyWorkbench: () => Promise<ConsoleDto>
  readonly view: ConsoleState
  readonly dispatch: ConsoleDispatch
  readonly theme: ThemeMode
  /** Current registry screen (board); undefined when no screen is visible. */
  readonly screen?: LazyExoticComponent<ComponentType<ScreenProps>>
  readonly settingsPane: string
  readonly onSettingsPaneChange: (pane: string) => void
  /** Closes settings — lands on the board (there is no back-stack). */
  readonly onClose: () => void
  readonly openWorkbench: () => void
  readonly runCardAction: (request: CardActionRequest) => Promise<void>
  readonly mission: MissionViewControls
  readonly shellChrome: ShellChrome
}

export default function MainSurface({
  mainView, onVerifyWorkbench, view, dispatch, theme, screen: ScreenComponent,
  settingsPane, onSettingsPaneChange, onClose,
  openWorkbench, runCardAction, mission, shellChrome,
}: MainSurfaceProps) {
  return (
    <div className="sa41-shell__content">
      {mainView === 'magpie' ? (
        /* User 20:18/20:22 · clicking the rail's Magpie mark replaces the ENTIRE content
         * page with the official native page: no dialog, no settings pane, no Pivot2
         * picker, no rewriting of the official UI. Same iframe recipe / src / sandbox
         * as WorkbenchModal.tsx (embed /magpie/?theme=light from the workbench DTO),
         * plus its blocked / loading fallback. The iframe fills sa41-card__page. */
        <MagpieNativePage onVerifyWorkbench={onVerifyWorkbench} />
      ) : mainView === 'worker' ? (
        /* SA-46 standalone worker CollectionPage. Kept as the shell's rendering path, but nothing
         * routes to it any more: settings no longer jumps here (no rail entry ever did). */
        <main className="sa41-card" data-mc="page">
          <div className="sa41-card__page">
            <Suspense fallback={<div className="mission-empty"><p>页面加载中…</p></div>}>
              <WorkerSurfaceHost view={view} dispatch={dispatch} theme={theme} fullPage onClose={onClose} />
            </Suspense>
          </div>
        </main>
      ) : (
        /* The board always stays mounted underneath — settings is layered on top of it, not a
         * replacement for it. */
        <main className="sa41-card" data-mc="page">
          <div className="sa41-card__page">
            <Suspense fallback={<div className="mission-empty"><p>页面加载中…</p></div>}>
              {ScreenComponent ? <ScreenComponent view={view} dispatch={dispatch} theme={theme} openWorkbench={openWorkbench} runCardAction={runCardAction} mission={mission} shellChrome={shellChrome} /> : null}
            </Suspense>
          </div>
        </main>
      )}
      {mainView === 'settings' ? (
        /* Settings dialog: Multica dialog primitives (scrim + centered floating content). The
         * worker embed is still a pane of settings — the `executors` nav entry swaps the right
         * content area, the left nav stays. Sizing override lives in styles/settings-multica.css
         * (.settings-dialog): the shared recipe tops out at 24rem, too narrow for 280px nav + content.
         * Clicking the scrim closes, but only when the scrim itself is the click target. */
        <>
          <McDialogOverlay
            data-mc="settings-scrim"
            onClick={(event) => { if (event.target === event.currentTarget) onClose() }}
          />
          <McDialogContent data-orca-settings-dialog="" className="settings-dialog" role="dialog" aria-modal="true" aria-label="设置">
            <Suspense fallback={null}>
              <SettingsModalHost
                view={view}
                dispatch={dispatch}
                theme={theme}
                initialPane={settingsPane}
                onPaneChange={onSettingsPaneChange}
                onClose={onClose}
              />
            </Suspense>
          </McDialogContent>
        </>
      ) : null}
    </div>
  )
}

/** The official Magpie page as the shell's main content — never a dialog. */
function MagpieNativePage({ onVerifyWorkbench }: { readonly onVerifyWorkbench: () => Promise<ConsoleDto> }) {
  const [consoleView, setConsoleView] = useState<ConsoleDto | null>(null)
  useEffect(() => {
    let active = true
    void onVerifyWorkbench()
      .then((value) => { if (active) setConsoleView(value) })
      .catch(() => {
        if (active) setConsoleView({ state: 'blocked', embed_url: null, open_url: null, message: '工作台配置读取失败；总控台和模型目录不受影响。' })
      })
    return () => { active = false }
  }, [onVerifyWorkbench])
  // WorkbenchModal.tsx: Magpie only recognizes light|dark; all product light themes map to light.
  const embedUrl = consoleView?.embed_url
    ? `${consoleView.embed_url}${consoleView.embed_url.includes('?') ? '&' : '?'}theme=light`
    : null
  const blocked = consoleView !== null && !embedUrl
  return (
    <main className="sa41-card" data-mc="page" data-mc-magpie-native="">
      <div className="sa41-card__page magpie-native">
        <iframe
          className="magpie-native__frame"
          src={embedUrl ?? undefined}
          title="Magpie 官方工作台"
          sandbox="allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox"
        />
        {blocked || !consoleView ? (
          <div className="magpie-native__notice" role="note">
            <strong>{consoleView ? (consoleView.state === 'unconfigured' ? '工作台未配置' : '安全嵌入暂不可用') : '正在读取'}</strong>
            <p>{consoleView?.message ?? '正在读取受信工作台配置…'}</p>
            {consoleView?.open_url ? <a className="pivot-btn" href={consoleView.open_url} target="_blank" rel="noopener noreferrer">故障兜底：独立打开官方工作台</a> : null}
          </div>
        ) : null}
      </div>
    </main>
  )
}
