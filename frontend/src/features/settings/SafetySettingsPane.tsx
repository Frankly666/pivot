/* SA-45 · Safety pane remounted into Multica SettingsSection / SettingsCard / SettingsRow.
 * Kernel fields unchanged; chrome only. Provenance: settings-layout.tsx.
 */
import { useContext, useState } from 'react'
import { AccessContext } from '../onboarding/access'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'
import { SettingsCard, SettingsRow, SettingsSection, SettingsStatus, SettingsTab, type SettingsTone } from './settingsChrome'

export default function SafetySettingsPane({ view, dispatch }: ScreenProps) {
  const security = useContext(AccessContext)
  const prefs = Object.entries(view.preferences)
  const model = view.settings?.model
  const [confirmPause, setConfirmPause] = useState(false)
  const [pausing, setPausing] = useState(false)
  const [pauseError, setPauseError] = useState('')

  async function changePaused(next: boolean) {
    if (pausing) return
    setPausing(true)
    setPauseError('')
    try {
      await dispatch.setPaused(next)
      setConfirmPause(false)
    } catch (error) {
      setPauseError(error instanceof Error ? error.message : '状态保存失败，请稍后重试。')
    } finally {
      setPausing(false)
    }
  }

  const protectionTone: SettingsTone = security?.access.mode === 'password' ? 'ok' : 'wait'
  const gateTone: SettingsTone = !view.connected ? 'wait' : view.paused ? 'wait' : 'ok'

  return (
    <SettingsTab title="安全与记忆" description="控制是否继续接收新任务，以及记住的偏好。" scope="account">
      {security && <SettingsSection title="访问安全" description="管理这台工作台的进入方式与当前浏览器会话。" anchor="access">
        <SettingsCard>
          <SettingsRow
            label={<span className="p2-row-title">访问密码</span>}
            description={security.access.mode === 'password' ? '密码保护已开启，修改后其他设备会退出。' : '未设置密码。使用此浏览器的人可以查看数据和派发任务。'}
          >
            <div className="p2-action-stack">
              <SettingsStatus tone={protectionTone}>
                {security.access.mode === 'password' ? '已开启' : '未设置'}
              </SettingsStatus>
              <Button onClick={security.manage}>{security.access.mode === 'password' ? '修改或关闭密码' : '设置密码'}</Button>
            </div>
          </SettingsRow>
          <SettingsRow label="此设备" description="退出后需要重新登录或配对。" tone="danger">
            <div className="p2-action-stack">
              <Button className="p2-btn-danger" onClick={security.signOut}>退出登录</Button>
            </div>
          </SettingsRow>
          <SettingsRow label="首次使用" description="检查配置、认识工作台或体验一次只读任务。">
            <div className="pv-guide-actions p2-action-stack">
              {security.paused && <Button onClick={security.guide}>继续引导</Button>}
              <Button onClick={security.restart}>重新查看引导</Button>
            </div>
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>}
      <SettingsSection title="运行门禁" description="暂停只阻止领取新任务，不会中断正在执行的任务。" anchor="pause">
        <SettingsCard>
          <SettingsRow
            label={<span className="p2-row-title">接收新任务</span>}
            description="暂停后主脑不再领取新任务，进行中的任务不受影响。"
            anchor="receive"
          >
            <div className="p2-action-stack p2-gate">
              <SettingsStatus tone={gateTone}>
                {!view.connected ? '连接中断' : view.paused ? '已暂停' : '运行中'}
              </SettingsStatus>
              {view.paused ? (
                <Button tone="primary" disabled={!view.connected || pausing} aria-busy={pausing}
                  onClick={() => void changePaused(false)}>
                  {pausing ? '正在恢复…' : '恢复运行'}
                </Button>
              ) : confirmPause ? (
                <span className="p2-confirm-actions" role="group" aria-label="确认暂停接收新任务">
                  <Button tone="warning" disabled={!view.connected || pausing} aria-busy={pausing}
                    onClick={() => void changePaused(true)}>
                    {pausing ? '正在暂停…' : '确认暂停'}
                  </Button>
                  <Button disabled={pausing} onClick={() => { setConfirmPause(false); setPauseError('') }}>取消</Button>
                </span>
              ) : (
                <Button tone="warning" disabled={!view.connected}
                  title={!view.connected ? '连接中断时无法暂停' : undefined}
                  onClick={() => setConfirmPause(true)}>
                  立即暂停
                </Button>
              )}
            </div>
          </SettingsRow>
          {!view.connected && (
            <p className="p2-row-note" role="status">控制面连接中断，恢复连接后才能修改运行门禁。</p>
          )}
          {pauseError && (
            <p className="p2-row-note" data-tone="danger" role="alert">
              {pauseError}
              <button type="button" onClick={() => void changePaused(!view.paused)}>重试</button>
            </p>
          )}
          <SettingsRow
            label="默认模型"
            description="在「执行器与模型」修改；下一轮对话生效。"
            anchor="model"
          >
            <span className="settings-row__value p2-code-value">{model ?? '未配置'}</span>
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>

      <SettingsSection title="用户偏好" description="主脑记住的偏好（服务端脱敏存储）。" anchor="preferences">
        <SettingsCard>
          <SettingsRow label="已记住的偏好" description={prefs.length === 0 ? '删除后下一轮对话生效。' : `共 ${prefs.length} 条`} align="start">
            <div className="settings-row__actions p2-pref-list">
              {prefs.length === 0 ? <span className="settings-row__value">暂无偏好</span> : null}
              {prefs.map(([k, v]) => (
                <button key={k} type="button" className="p2-pref-chip" title={`${k}: ${v}`}
                  aria-label={`${k} 删除偏好`}
                  onClick={() => void dispatch.savePreference(k, null)}>
                  <span className="p2-pref-chip__key">{k}</span>{' '}
                  <span className="p2-pref-chip__remove" aria-hidden="true">删除</span>
                </button>
              ))}
            </div>
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>
    </SettingsTab>
  )
}
