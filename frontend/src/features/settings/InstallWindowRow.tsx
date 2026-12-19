import { useId, useState, useSyncExternalStore } from 'react'
import { SettingsCard, SettingsRow } from './settingsChrome'
import { installWindow, openPivotWindow } from './installWindow'
import './install-window.css'

const descriptions = {
  manual: '在单独的窗口中使用 Pivot，也可以安装到桌面。',
  insecure: '当前内网地址支持临时窗口。安装方式见说明。',
  ready: '安装后可从桌面或主屏幕打开，使用时仍需联网。',
  prompting: '请在浏览器中确认安装。',
  accepted: '已确认安装，请在设备的应用列表中查看进度。',
  dismissed: '已取消安装。稍后可从浏览器菜单重试。',
  failed: '未能打开安装提示，请尝试从浏览器菜单安装。',
  installed: '已安装 Pivot，可从设备的应用列表打开。',
  standalone: '当前已在独立窗口中使用 Pivot。',
}

export function InstallWindowRow() {
  const state = useSyncExternalStore(installWindow.subscribe, installWindow.snapshot, installWindow.snapshot)
  const [expanded, setExpanded] = useState(false)
  const [opened, setOpened] = useState(false)
  const guideId = useId()
  const manual = state === 'manual' || state === 'insecure' || state === 'dismissed' || state === 'failed'
  const canInstall = state === 'ready' || state === 'prompting'
  return (
    <SettingsCard>
      <SettingsRow label="Pivot 独立窗口" anchor="install-pivot" description={
        <span role="status">{(manual || state === 'ready') && opened
          ? '浏览器可能改用新标签页。若未打开，请检查本站的弹窗权限。'
          : descriptions[state]}</span>
      }>
        {(manual || canInstall) && (
          <div className="pivot-install-actions">
            <button type="button" className="mc-btn mc-btn--outline mc-btn--sm" onClick={() => {
              openPivotWindow(window)
              setOpened(true)
            }}>在独立窗口打开</button>
            {canInstall ? (
              <button type="button" className="mc-btn mc-btn--sm" disabled={state === 'prompting'}
                onClick={() => void installWindow.install()}>安装 Pivot</button>
            ) : (
              <button type="button" className="mc-btn mc-btn--sm" aria-expanded={expanded}
                aria-controls={guideId} onClick={() => setExpanded(value => !value)}>
                {expanded ? '收起说明' : '安装说明'}
              </button>
            )}
          </div>
        )}
      </SettingsRow>
      {manual && (
        <div className="pivot-install-guide" id={guideId} hidden={!expanded}>
          <div>安装后仍需连接 Pivot 服务。首次打开可能需要重新登录。</div>
          <div>在 macOS 14 或更高版本中，用 Safari 打开 Pivot，选择“文件” → “添加到程序坞”。</div>
          <div>在 Chrome 或 Edge 中，用 HTTPS 或本机地址打开 Pivot，在地址栏或菜单中查找安装选项。</div>
          <div>在 iPhone 或 iPad 上，用 Safari 选择“分享” → “添加到主屏幕”。如有“作为网页 App 打开”选项，请开启。</div>
        </div>
      )}
    </SettingsCard>
  )
}
