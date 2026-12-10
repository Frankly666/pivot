/** SA-45 / SA-46 · the shell's main content area: board / settings full page / in-shell worker page.
 * Split out of AppShell (shape budget: one file ≤ 300 non-empty lines). AppShell still owns the
 * state machine and every handler; this file only renders the single page `mainView` names.
 * Registry-driven like AppShell: hosts come from registry/settings, never from features/* (F2).
 * Multica provenance: dashboard-layout.tsx AppShellCard (card + page), settings-layout.tsx
 * (full-page settings variant), collection-page.tsx (in-shell CollectionPage).
 */
import { Suspense, type ComponentType, type LazyExoticComponent } from 'react'
import type { CardActionRequest } from '../../contracts/api'
import type { ThemeMode } from '../../lib/prefs'
import type { ConsoleState } from '../../lib/store'
import { SettingsModalHost, WorkerSurfaceHost } from '../../registry/settings'
import type { ConsoleDispatch, MissionViewControls, ScreenProps, ShellChrome } from '../../registry/types'

/** Main content area: board (default) / SA-45 settings full page / SA-46 in-shell worker page. */
export type MainView = 'board' | 'settings' | 'worker'

interface MainSurfaceProps {
  /** Exactly one of the three mutually exclusive pages (board / settings / worker). */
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
      {mainView === 'settings' ? (
        /* SA-45: Multica full-page settings (no modal scrim / fixed 1100×720 dialog).
         * worker embed: the `executors` nav entry is a pane of this page — it renders the embedded
         * ExecutorsPane in the right content area and the left settings nav stays. */
        <main className="sa41-card sa41-card--settings" data-mc="page">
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
        </main>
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
        <main className="sa41-card" data-mc="page">
          <div className="sa41-card__page">
            <Suspense fallback={<div className="mission-empty"><p>页面加载中…</p></div>}>
              {ScreenComponent ? <ScreenComponent view={view} dispatch={dispatch} theme={theme} openWorkbench={openWorkbench} runCardAction={runCardAction} mission={mission} shellChrome={shellChrome} /> : null}
            </Suspense>
          </div>
        </main>
      )}
    </div>
  )
}
