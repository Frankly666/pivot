import type { ScreenProps } from '../../registry/types'

export default function ChannelsSettingsPane({ view }: ScreenProps) {
  const channels = view.settings?.channels ?? []
  return (
    <div className="mission-chat-list">
      {channels.length === 0 ? <p className="mission-card__summary">暂未配置外部渠道（通用卡片骨架就绪）</p> : null}
      {channels.map((ch) => (
        <div key={ch.name} className="mission-card">
          <div className="mission-col__head">
            <strong>{ch.name}</strong>
            <span className="chip">{ch.status || 'configured'}</span>
          </div>
          <a className="pivot-btn" href={`/api/v1/user/channels/${ch.name}/login`} target="_blank" rel="noreferrer">
            去登录
          </a>
        </div>
      ))}
    </div>
  )
}
