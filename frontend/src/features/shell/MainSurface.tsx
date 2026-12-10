/** SA-45 / SA-46 · the shell's main content area: board / settings dialog / in-shell worker page.
 * Split out of AppShell (shape budget: one file ≤ 300 non-empty lines). AppShell still owns the
 * state machine and every handler; this file only renders what `mainView` names.
 * Registry-driven like AppShell: hosts come from registry/settings, never from features/* (F2).
 * Multica provenance: dashboard-layout.tsx AppShellCard (card + page), settings-layout.tsx
 * (settings), collection-page.tsx (in-shell CollectionPage). Settings is a dialog layered over the
 * board (McDialogOverlay / McDialogContent from ui/multica-primitives), not a page replacement.
 */
import { Suspense, type ComponentType, type LazyExoticComponent } from 'react'
import type { CardActionRequest } from '../../contracts/api'
import type { ThemeMode } from '../../lib/prefs'
import type { ConsoleState } from '../../lib/store'
import { SettingsModalHost, WorkerSurfaceHost } from '../../registry/settings'
import type { ConsoleDispatch, MissionViewControls, ScreenProps, ShellChrome } from '../../registry/types'
import { McDialogContent, McDialogOverlay } from '../../ui/multica-primitives'

/** Main content area: board (default) / SA-45 settings dialog / SA-46 in-shell worker page. */
export type MainView = 'board' | 'settings' | 'worker'

interface MainSurfaceProps {
  /** Board or worker page underneath; `settings` adds the dialog on top of the board. */
  readonly mainView: MainView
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
  mainView, view, dispatch, theme, screen: ScreenComponent,
  settingsPane, onSettingsPaneChange, onClose,
  openWorkbench, runCardAction, mission, shellChrome,
}: MainSurfaceProps) {
  return (
    <div className="sa41-shell__content">
      {mainView === 'worker' ? (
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
          <McDialogContent className="settings-dialog" role="dialog" aria-modal="true" aria-label="设置">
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
