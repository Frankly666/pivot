import { Suspense, useContext, useEffect, useRef, useState } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import { AccessContext } from '../onboarding/access'
import { isCloud, isIntranetHttp, isRestrictedCloud } from '../../lib/cloud'
import { CloudSetup } from './CloudSetup'
import { IntranetAgentHub } from './IntranetAgentHub'
import './phone-settings.css'
import './selection-controls.css'
import './settings-shell.css'
import { useSettingsPanes } from '../../registry/settings'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import type { ScreenProps } from '../../registry/types'
import { SettingsHeaderContext } from './settingsChrome'
import { ReleaseStatus } from './ReleaseStatus'
import { ReleaseUpdate } from './ReleaseUpdate'
import { useBodyFlag } from '../../ui/surfaceState'
import { MainBrainModelRow, settingsGroups } from './settingsModalMeta'
import { SettingsModalTabs } from './SettingsModalTabs'

export default function SettingsPage({
  view, dispatch, onClose, initialPane, onPaneChange, onOpenMagpie, ...screenProps
}: ScreenProps & {
  readonly onClose: () => void
  readonly initialPane?: string
  readonly onPaneChange?: (pane: string) => void
  readonly onOpenMagpie?: () => void
}) {
  const onboarding = useContext(AccessContext)
  useBodyFlag('settingsMounted', true, 'html')
  const ordered = useSettingsPanes()
  const [activeId, setActiveId] = useState(() => ordered.find((p) => p.id === initialPane)?.id ?? ordered[0]?.id ?? '')
  const heading = useRef<HTMLHeadingElement>(null)
  const [scrolled, setScrolled] = useState(false)
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane
  const groups = settingsGroups(ordered)
  const currentGroup = groups.find(group => group.entries.some(entry => entry.id === activeId))?.label

  useEffect(() => {
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true })
  }, [])
  useEffect(() => {
    if (activeId) onPaneChange?.(activeId)
    setScrolled(false)
  }, [activeId, onPaneChange])
  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && document.querySelector('dialog.pivot-update-panel:modal')) return
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing && !(event.target instanceof HTMLSelectElement)) onClose()
    }
    document.addEventListener('keydown', handleKey)
    return () => document.removeEventListener('keydown', handleKey)
  }, [onClose])

  return (
    <div className="settings-page p2-settings" data-mc="settings" data-pane={current?.id} role="region" aria-label="设置">
      <SettingsModalTabs ordered={ordered} activeId={current?.id ?? ''} onClose={onClose} onOpenPane={setActiveId} />
      <div className="settings-page__main p2-settings__main">
        <header data-guide="version" className="settings-page__head p2-settings__head" data-scrolled={scrolled}>
          <nav aria-label="设置路径" className="prefs-path p2-settings__crumb"><span>设置</span><span aria-hidden="true">/</span><span>{currentGroup}</span><span aria-hidden="true">/</span><strong aria-current="page">{current?.title}</strong></nav>
          <div className="p2-settings__head-actions">
            {!isRestrictedCloud() && screenProps.mission?.onOpenDailyConfig && <button type="button" className="p2-settings__quick-config" onClick={() => screenProps.mission?.onOpenDailyConfig?.(undefined, 'codex')}><SlidersHorizontal size={13} aria-hidden="true" />一键配置</button>}
            {(!isCloud() || isIntranetHttp()) && <ReleaseStatus />}
            {isIntranetHttp() && <ReleaseUpdate settings />}
          </div>
        </header>
        <div key={activeId} className="settings-page__content p2-settings__content" onScroll={event => setScrolled(event.currentTarget.scrollTop > 1)}>
          <div className="settings-page__content-inner p2-settings__content-inner">
            <div className="p2-settings__page-head"><div>
              <h1 tabIndex={-1} ref={heading}>{current?.title}</h1>
              {current?.id === 'executors' && !isCloud() && <p className="settings-page__subtitle">选择对话模型，管理可用工具与已连接设备。</p>}
              {current?.id === 'executors' && isIntranetHttp() && <p className="settings-page__subtitle">选择主脑模型，管理官方 Agent 与本机/远程执行环境。</p>}
            </div>{onboarding?.paused && current?.id === 'appearance' && <button className="pv-reminder" onClick={onboarding.guide}>继续首次使用引导 →</button>}</div>
            <SettingsHeaderContext.Provider value={true}>
              {current?.id === 'executors' && !isCloud() && <div className="brain-settings"><MainBrainModelRow view={view} dispatch={dispatch} /></div>}
              <Suspense fallback={<SurfacePlaceholder variant="settings-pane" label="加载中…" />}>
                {current?.id === 'executors' && isCloud()
                  ? (isIntranetHttp() ? <IntranetAgentHub view={view} dispatch={dispatch} onOpenMagpie={onOpenMagpie} onOpenDailyConfig={screenProps.mission?.onOpenDailyConfig} /> : <CloudSetup dispatch={dispatch} />)
                  : Pane && <Pane view={view} dispatch={dispatch} {...screenProps} />}
              </Suspense>
            </SettingsHeaderContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}
