/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__settings__SchemaSettingsPane.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:573 (data-act="locate")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { ScreenProps } from '../../registry/types'
import { Button, MoonGlyph, SunGlyph } from '../../ui/primitives'

export default function SchemaSettingsPane({ view, dispatch, theme }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  return (
    <div>
      <div className="settings-row">
        <div className="settings-row__label"><b>外观主题</b><span>选择适合当下光线的界面。</span></div>
        <div className="settings-row__actions" role="group" aria-label="外观主题">
          <Button className={theme === 'light' ? 'is-active' : ''} aria-pressed={theme === 'light'} onClick={() => dispatch.setTheme('light')}><SunGlyph />浅色</Button>
          <Button className={theme === 'dark' ? 'is-active' : ''} aria-pressed={theme === 'dark'} onClick={() => dispatch.setTheme('dark')}><MoonGlyph />深色</Button>
        </div>
      </div>
      {schemaItems.map((it) => (
        <div key={it.key} className="settings-row">
          <div className="settings-row__label"><b>{it.schema.title || it.key}</b><span>由服务端下发的界面参数。</span></div>
          <input
            className="settings-row__input"
            aria-label={it.schema.title || it.key}
            defaultValue={String(it.schema.description || '')}
            onBlur={(e) => void dispatch.saveUiSetting(it.key, { ...it.schema, value: e.target.value })}
          />
        </div>
      ))}
    </div>
  )
}
