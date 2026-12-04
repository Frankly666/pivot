import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'

export default function SafetySettingsPane({ view, dispatch }: ScreenProps) {
  const prefs = Object.entries(view.preferences)
  const model = view.settings?.model
  return (
    <div>
      <div className="settings-row">
        <div className="settings-row__label"><b>接收新任务</b><span>暂停后主脑不再领取新任务，进行中的任务不受影响。</span></div>
        <div className="settings-row__actions">
          <Button tone={view.paused ? 'primary' : 'warning'} disabled={!view.connected} onClick={() => void dispatch.setPaused(!view.paused)}>
            {view.paused ? '恢复运行' : '立即暂停'}
          </Button>
        </div>
      </div>
      <div className="settings-row">
        <div className="settings-row__label"><b>默认模型</b><span>在 Magpie 工作台修改；下一回合生效。</span></div>
        <span className="settings-row__value">{model ?? '未配置'}</span>
      </div>
      <div className="settings-row">
        <div className="settings-row__label"><b>用户偏好</b><span>主脑记住的偏好（服务端脱敏存储）。</span></div>
        <div className="settings-row__actions">
          {prefs.length === 0 ? <span className="settings-row__value">暂无偏好</span> : null}
          {prefs.map(([k, v]) => (
            <Button key={k} title={`${k}: ${v}`} onClick={() => void dispatch.savePreference(k, null)}>删除「{k}」</Button>
          ))}
        </div>
      </div>
    </div>
  )
}
