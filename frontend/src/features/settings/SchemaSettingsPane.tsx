import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'

export default function SchemaSettingsPane({ view, dispatch, theme }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  return (
    <div className="mission-chat-list">
      <div className="mission-col__head">
        <span>外观主题</span>
        <div className="settings-row__actions">
          <Button disabled title={theme === 'light' ? '当前为浅色主题' : '当前为深色主题'}>当前：{theme === 'light' ? '浅色' : '深色'}</Button>
        </div>
      </div>
      <div className="mission-col__head">
        <span>当前路由模型</span>
        <span className="chip">{view.settings?.model ?? 'cursor/grok-4.7@500k'}</span>
      </div>
      {schemaItems.map((it) => (
        <div key={it.key} className="mission-col__head">
          <span>{it.schema.title || it.key}</span>
          <input
            className="mission-search"
            defaultValue={String(it.schema.description || '')}
            onBlur={(e) => void dispatch.saveUiSetting(it.key, { ...it.schema, value: e.target.value })}
          />
        </div>
      ))}
    </div>
  )
}
