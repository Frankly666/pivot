/* SA-45 · Safety pane remounted into Multica SettingsSection / SettingsCard / SettingsRow.
 * Kernel fields unchanged; chrome only. Provenance: settings-layout.tsx.
 */
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'

export default function SafetySettingsPane({ view, dispatch }: ScreenProps) {
  const prefs = Object.entries(view.preferences)
  const model = view.settings?.model
  return (
    <SettingsTab title="安全与记忆" description="控制是否继续接收新任务，以及记住的偏好。" scope="account">
      <SettingsSection title="运行门禁" anchor="pause">
        <SettingsCard>
          <SettingsRow
            label="接收新任务"
            description="暂停后主脑不再领取新任务，进行中的任务不受影响。"
            anchor="receive"
          >
            <Button tone={view.paused ? 'primary' : 'warning'} disabled={!view.connected} onClick={() => void dispatch.setPaused(!view.paused)}>
              {view.paused ? '恢复运行' : '立即暂停'}
            </Button>
          </SettingsRow>
          <SettingsRow
            label="默认模型"
            description="在 Magpie 工作台修改；下一回合生效。"
            anchor="model"
          >
            <span className="settings-row__value">{model ?? '未配置'}</span>
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>

      <SettingsSection title="用户偏好" description="主脑记住的偏好（服务端脱敏存储）。" anchor="preferences">
        <SettingsCard>
          <SettingsRow label="已记住的偏好" description={prefs.length === 0 ? '暂无偏好' : `共 ${prefs.length} 条`} align="start">
            <div className="settings-row__actions">
              {prefs.length === 0 ? <span className="settings-row__value">暂无偏好</span> : null}
              {prefs.map(([k, v]) => (
                <Button key={k} title={`${k}: ${v}`} onClick={() => void dispatch.savePreference(k, null)}>删除「{k}」</Button>
              ))}
            </div>
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>
    </SettingsTab>
  )
}
