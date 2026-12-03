import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'

export default function SafetySettingsPane({ view, dispatch }: ScreenProps) {
  const prefs = Object.entries(view.preferences)
  return (
    <div className="mission-chat-list">
      <div className="mission-col__head">
        <span>全局自动化开关</span>
        <Button
          tone={view.paused ? 'primary' : 'warning'}
          onClick={() => void dispatch.setPaused(!view.paused)}
        >
          {view.paused ? '恢复运行' : '立即暂停'}
        </Button>
      </div>
      <div className="mission-card">
        <strong>用户偏好（服务端脱敏存储）</strong>
        {prefs.length === 0 ? <p className="mission-card__summary">暂无偏好</p> : null}
        {prefs.map(([k, v]) => (
          <div key={k} className="mission-col__head">
            <span>{k}: {v}</span>
            <Button onClick={() => void dispatch.savePreference(k, null)}>删除</Button>
          </div>
        ))}
      </div>
    </div>
  )
}
