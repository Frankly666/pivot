/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__settings__SafetySettingsPane.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:920 (data-act="close-workbench")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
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
