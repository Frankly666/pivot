/* SA-45 · Safety pane remounted into Multica SettingsSection / SettingsCard / SettingsRow.
 * Kernel fields unchanged; chrome only. Provenance: settings-layout.tsx.
 */
import { useContext } from 'react'
import { AccessContext } from '../onboarding/access'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'

export default function SafetySettingsPane({ view, dispatch }: ScreenProps) {
  const security = useContext(AccessContext)
  const prefs = Object.entries(view.preferences)
  const model = view.settings?.model
  return (
    <SettingsTab title="安全与记忆" description="控制是否继续接收新任务，以及记住的偏好。" scope="account">
      {security && <SettingsSection title="访问安全" anchor="access">
        <SettingsCard>
          <SettingsRow label="访问密码" description={security.access.mode === 'password' ? '密码保护已开启，修改后其他设备会退出。' : '未设置密码。使用此浏览器的人可以查看数据和派发任务。'}>
            <Button onClick={security.manage}>{security.access.mode === 'password' ? '修改或关闭密码' : '设置密码'}</Button>
          </SettingsRow>
          <SettingsRow label="此设备" description="退出后需要重新登录或配对。">
            <Button onClick={security.signOut}>退出登录</Button>
          </SettingsRow>
          <SettingsRow label="首次使用" description="检查配置、认识工作台或体验一次只读任务。">
            <div className="pv-guide-actions">
              {security.paused && <Button onClick={security.guide}>继续引导</Button>}
              <Button onClick={security.restart}>重新查看引导</Button>
            </div>
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>}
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
