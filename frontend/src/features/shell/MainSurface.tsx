import { hasNativeMagpie, isCloud, NATIVE_MAGPIE_PATH } from '../../lib/cloud'
import { CloudSetup } from '../settings/CloudSetup'
/** One page fills the workspace next to the app rail. Activity keeps drafts and
 * selection while suspending the board's subscriptions and keyboard handlers. */
import { Activity, Suspense, useEffect, useState, useSyncExternalStore, type ComponentType, type LazyExoticComponent, type ReactNode } from 'react'
import type { CardActionRequest, ConsoleDto } from '../../contracts/api'
import type { ThemeMode } from '../../lib/prefs'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import type { ConsoleState } from '../../lib/store'
import { SettingsPageHost, WorkerSurfaceHost } from '../../registry/settings'
import type { ConsoleDispatch, MissionViewControls, ScreenProps, ShellChrome } from '../../registry/types'
import { getConnectionState, getShellViewMeta } from './shellModel'
import { LazySurface } from '../../ui/LazySurface'
import { TransportError } from '../../lib/transport'

/** Main content area: board (default) / settings page / SA-46 in-shell worker page /
 * User 20:18 Magpie native page (the whole area right of the rail becomes the official iframe). */
import { SCREENS } from '../../registry/screens'
const Daily = SCREENS.find(screen => screen.id === 'daily')?.mount
export type MainView = 'daily' | 'board' | 'settings' | 'worker' | 'magpie' | `screen:${string}`

interface MainSurfaceProps {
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
  readonly statusBar?: ReactNode
}

export default function MainSurface({
  mainView, onVerifyWorkbench, view, dispatch, theme, screen: ScreenComponent,
  settingsPane, onSettingsPaneChange, onClose,
  openWorkbench, runCardAction, mission, shellChrome, statusBar,
}: MainSurfaceProps) {
  const workspace = SCREENS.find(entry => entry.workspaceIcon && mainView === `screen:${entry.id}` && entry.visible(view))
  const Workspace = workspace?.mount
  const cloud = isCloud()
  const nativeMagpie = hasNativeMagpie()
  const viewMeta = getShellViewMeta(mainView)
  const surfaceId = 'pivot-main-content'
  const connectionState = getConnectionState(view.connected, view.initialSnapshot === 'loading', !!view.activityResyncing)
  return (
    <div className="sa41-shell__content" id={surfaceId} tabIndex={-1} data-surface-region={mainView}
      data-surface-kind={viewMeta.kind} data-surface-state={connectionState}
      aria-describedby="pivot-shell-status">
      <Activity mode={mainView === 'board' ? 'visible' : 'hidden'}>
        <main className="sa41-card" data-mc="page" aria-label={viewMeta.label}>
          <div className="sa41-card__page">
            <LazySurface label={viewMeta.label}>
              <Suspense fallback={<div className="mission-empty" role="status"><p>页面加载中…</p></div>}>
                {ScreenComponent && <ScreenComponent view={view} dispatch={dispatch} theme={theme}
                  openWorkbench={openWorkbench} runCardAction={runCardAction} mission={mission} shellChrome={shellChrome} />}
              </Suspense>
            </LazySurface>
          </div>
        </main>
      </Activity>
      {Workspace && <main className="sa41-card" aria-label={workspace?.title}>
        <LazySurface label={workspace?.title ?? '页面'}>
          <Suspense fallback={<p className="p2-surface-announcer" role="status">正在打开{workspace?.title}…</p>}>
            <Workspace view={view} dispatch={dispatch} theme={theme} registeredDetail={mission.registeredDetail} />
          </Suspense>
        </LazySurface>
      </main>}
      {mainView === 'daily' && Daily && <main className="sa41-card" aria-label={viewMeta.label}>
        <LazySurface label="对话">
          <Suspense fallback={<p className="p2-surface-announcer" role="status">正在打开对话…</p>}>
            <Daily view={view} dispatch={dispatch} theme={theme} mission={mission} />
          </Suspense>
        </LazySurface>
      </main>}
      {mainView === 'settings' && (
        <main className="sa41-card sa41-card--settings" aria-label={viewMeta.label}>
          <LazySurface label="设置">
            <Suspense fallback={<p className="p2-surface-announcer" role="status">正在加载设置…</p>}>
              <SettingsPageHost view={view} dispatch={dispatch} theme={theme} initialPane={settingsPane}
                onPaneChange={onSettingsPaneChange} onClose={onClose} mission={mission} />
            </Suspense>
          </LazySurface>
        </main>
      )}
      {mainView === 'magpie' && (cloud && !nativeMagpie
        ? <main className="sa41-card" data-mc="page" aria-label={viewMeta.label}><CloudSetup dispatch={dispatch} page /></main>
        : nativeMagpie
          ? <MagpieIntranetPage />
          : <MagpieNativePage onVerifyWorkbench={onVerifyWorkbench} />)}
      {mainView === 'worker' && (
        <main className="sa41-card" data-mc="page" aria-label={viewMeta.label}>
          <LazySurface label="Worker">
            <Suspense fallback={<p className="p2-surface-announcer" role="status">正在加载 Worker…</p>}>
              <WorkerSurfaceHost view={view} dispatch={dispatch} theme={theme} fullPage onClose={onClose} />
            </Suspense>
          </LazySurface>
        </main>
      )}
      {statusBar}
    </div>
  )
}

function MagpieIntranetPage() {
  return (
    <main className="sa41-card" data-mc="page" data-mc-magpie-native="">
      <div className="sa41-card__page magpie-native">
        <iframe
          className="magpie-native__frame"
          src={NATIVE_MAGPIE_PATH}
          title="Magpie 官方工作台"
          sandbox="allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox"
        />
      </div>
    </main>
  )
}

/** The official Magpie page as the shell's main content — never a dialog. */
function MagpieNativePage({ onVerifyWorkbench }: { readonly onVerifyWorkbench: () => Promise<ConsoleDto> }) {
  const [consoleView, setConsoleView] = useState<ConsoleDto | null>(null)
  const [attempt, setAttempt] = useState(0)
  const embedTheme = useSyncExternalStore(
    subscribeAppearance,
    () => resolveAppearance(getAppearanceMode()),
    () => 'light' as const,
  )
  useEffect(() => {
    let active = true
    void onVerifyWorkbench().then((value) => { if (active) setConsoleView(value) }).catch((cause: unknown) => {
      const auth = cause instanceof TransportError && (cause.status === 401 || cause.status === 403) && !/^HTTP \d+$/.test(cause.message)
      if (active) setConsoleView({ state: 'blocked', embed_url: null, open_url: null, message: auth ? cause.message : '无法读取工作台配置。你仍可使用看板和模型目录。' })
    })
    return () => { active = false }
  }, [onVerifyWorkbench, attempt])
  // WorkbenchModal.tsx: Magpie only recognizes light|dark; follow the resolved appearance mode.
  const embedUrl = consoleView?.embed_url
    ? `${consoleView.embed_url}${consoleView.embed_url.includes('?') ? '&' : '?'}theme=${embedTheme}`
    : null
  const blocked = consoleView !== null && !embedUrl
  return (
    <main className="sa41-card" data-mc="page" data-mc-magpie-native="">
      <div className="sa41-card__page magpie-native">
        <iframe
          className="magpie-native__frame"
          src={embedUrl ?? undefined}
          inert={!embedUrl}
          title="Magpie 官方工作台"
          sandbox="allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox"
        />
        {blocked || !consoleView ? (
          <div className="magpie-native__notice" role="status" aria-live="polite">
            <strong>{consoleView ? (consoleView.state === 'unconfigured' ? '工作台未配置' : consoleView.message.includes('登录') ? '未登录' : '安全嵌入暂不可用') : '正在读取'}</strong>
            <p>{consoleView?.message ?? '正在读取受信工作台配置…'}</p>
            <div className="magpie-native__actions">
              <button type="button" className="pivot-btn" aria-disabled={!consoleView}
                onClick={() => {
                  if (!consoleView) return
                  setConsoleView(null)
                  setAttempt(value => value + 1)
                }}>{consoleView ? '重新检查' : '正在检查…'}</button>
              {consoleView?.open_url ? <a className="pivot-btn" href={consoleView.open_url} target="_blank" rel="noopener noreferrer">独立打开官方工作台</a> : null}
            </div>
          </div>
        ) : null}
      </div>
    </main>
  )
}
