/* Appearance settings: single Orca-aligned monochrome palette with light/dark/system mode. */
import { useState, useSyncExternalStore, type CSSProperties, type ReactNode } from 'react'
import { Monitor, Moon, Sun } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import { getAppearanceMode, getDisplayOptions, setDisplayOption, setAppearanceMode, subscribeAppearance } from '../../lib/appearance'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'
import { InstallWindowRow } from './InstallWindowRow'
import { SegmentedToggle } from './SegmentedToggle'
import { McSwitch } from '../../ui/multica-primitives'
import { SchemaContentTextSection } from './SchemaContentTextSection'
import type { CodeFont, CjkFont, LeadingChoice, ModeChoice, UiFont } from './schemaSettingsHelpers'
import { CJK_FONT_FAMILY, DEFAULT_FONT_SIZE, FOLLOW_UI, UI_FONT_FAMILY } from './schemaSettingsHelpers'

type ModeIconChoice = ModeChoice
function modeIcon(choice: ModeIconChoice): ReactNode {
  if (choice === 'light') return <><Sun size={16} aria-hidden="true" />浅色</>
  if (choice === 'dark') return <><Moon size={16} aria-hidden="true" />深色</>
  return <><Monitor size={16} aria-hidden="true" />跟随系统</>
}

export default function SchemaSettingsPane({ view, dispatch }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  const mode = useSyncExternalStore(subscribeAppearance, getAppearanceMode, getAppearanceMode)
  const { density, reduceMotion, highContrast } = useSyncExternalStore(subscribeAppearance, getDisplayOptions, getDisplayOptions)
  const [uiFont, setUiFont] = useState<UiFont>('inter'), [uiCjkFont, setUiCjkFont] = useState<CjkFont>('sans')
  const [fontSize, setFontSize] = useState(DEFAULT_FONT_SIZE), [contentFont, setContentFont] = useState<UiFont | typeof FOLLOW_UI>(FOLLOW_UI)
  const [contentCjkFont, setContentCjkFont] = useState<CjkFont | typeof FOLLOW_UI>(FOLLOW_UI), [codeFont, setCodeFont] = useState<CodeFont>('geist')
  const [contentSize, setContentSize] = useState<number | typeof FOLLOW_UI>(FOLLOW_UI), [contentLeading, setContentLeading] = useState<LeadingChoice>('default')
  const followUi = contentSize === FOLLOW_UI
  const contentSizeValue = followUi ? fontSize : contentSize
  const sampleFont = contentFont === FOLLOW_UI ? uiFont : contentFont
  const sampleCjk = contentCjkFont === FOLLOW_UI ? uiCjkFont : contentCjkFont
  const sampleStyle: CSSProperties = { fontFamily: [UI_FONT_FAMILY[sampleFont], CJK_FONT_FAMILY[sampleCjk]].filter(Boolean).join(', ') || undefined,
    fontSize: `${contentSizeValue}px`, lineHeight: contentLeading === 'compact' ? 1.5 : contentLeading === 'relaxed' ? 1.85 : 1.68 }
  return <SettingsTab title="外观" description="浅深模式与界面参数。" scope="device"><div className="p2-appearance" data-appearance-pane="">
    <SettingsSection title="颜色" description="统一使用黑白中性配色，仅切换浅色与深色模式。" anchor="color" className="p2-appearance__section">
      <SettingsCard><SettingsRow label="模式" description="跟随系统时会随设备的浅深色偏好切换。" anchor="mode"><div className="p2-appearance__segmented">
        <SegmentedToggle<ModeChoice> ariaLabel="模式" value={mode} onChange={setAppearanceMode} buttonClassName="mc-segmented__btn--mode"
          options={[['light', modeIcon('light')], ['dark', modeIcon('dark')], ['system', modeIcon('system')]]} />
      </div></SettingsRow></SettingsCard>
    </SettingsSection>
    <SettingsSection title="独立窗口" description="将 Pivot 作为独立窗口使用，或安装到桌面与主屏幕。" anchor="install-window" className="p2-appearance__section"><InstallWindowRow /></SettingsSection>
    <SchemaContentTextSection uiFont={uiFont} uiCjkFont={uiCjkFont} fontSize={fontSize} contentFont={contentFont} contentCjkFont={contentCjkFont} codeFont={codeFont} contentSize={contentSize} contentLeading={contentLeading}
      setUiFont={setUiFont} setUiCjkFont={setUiCjkFont} setFontSize={setFontSize} setContentFont={setContentFont} setContentCjkFont={setContentCjkFont} setCodeFont={setCodeFont} setContentSize={setContentSize} setContentLeading={setContentLeading} sampleStyle={sampleStyle} />
    <SettingsSection title="布局与辅助功能" description="调整信息密度、动效和对比度。" anchor="layout" className="p2-appearance__section"><SettingsCard>
      <SettingsRow label="信息密度" description="调整桌面侧边栏、对话历史和搜索结果的行间距。" anchor="density"><div className="p2-appearance__segmented"><SegmentedToggle ariaLabel="信息密度" value={density} onChange={next => setDisplayOption('density', next)} buttonClassName="px-3 py-1 text-label" options={[['compact', '紧凑'], ['default', '标准'], ['comfortable', '宽松']]} /></div></SettingsRow>
      <SettingsRow label="减少动态效果" description="关闭动画和过渡效果。未开启此选项时，仍遵循系统设置。" anchor="reduce-motion"><McSwitch aria-label="减少动态效果" checked={reduceMotion} onClick={() => setDisplayOption('reduceMotion', !reduceMotion)} /></SettingsRow>
      <SettingsRow label="提高对比度" description="次要文字更深，边框更明显。" anchor="high-contrast"><McSwitch aria-label="提高对比度" checked={highContrast} onClick={() => setDisplayOption('highContrast', !highContrast)} /></SettingsRow>
    </SettingsCard></SettingsSection>
    {schemaItems.length > 0 && <SettingsSection title="界面参数" description="由服务端下发的界面参数。" anchor="schema" className="p2-appearance__section"><SettingsCard>{schemaItems.map(it => <SettingsRow key={it.key} label={it.schema.title || it.key} description="由服务端下发的界面参数。" anchor={it.key}><input className="settings-row__input p2-input" aria-label={it.schema.title || it.key} defaultValue={String(it.schema.description || '')} onBlur={event => void dispatch.saveUiSetting(it.key, { ...it.schema, value: event.target.value })} /></SettingsRow>)}</SettingsCard></SettingsSection>}
  </div></SettingsTab>
}
