/* Appearance settings: single Orca-aligned monochrome palette with light/dark/system
 * mode, typography preview controls, density, motion and contrast preferences.
 */
import { useState, useSyncExternalStore, type CSSProperties, type ReactNode } from 'react'
import { Monitor, Moon, Sun } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import {
  getAppearanceMode,
  getDisplayOptions,
  setDisplayOption,
  type Density,
  setAppearanceMode,
  subscribeAppearance,
} from '../../lib/appearance'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'
import { InstallWindowRow } from './InstallWindowRow'
import { SegmentedToggle } from './SegmentedToggle'
import { McSwitch } from '../../ui/multica-primitives'
import { AppearanceSelect, AppearanceSlider, type AppearanceOption } from './appearanceControls'

type ModeChoice = 'light' | 'dark' | 'system'
type LeadingChoice = 'compact' | 'default' | 'relaxed'
type UiFont = 'inter' | 'system' | 'serif' | 'mono'
type CjkFont = 'sans' | 'serif' | 'kai'
type CodeFont = 'geist' | 'jetbrains' | 'system'
/** packages/core/appearance/index.ts: FOLLOW_UI */
const FOLLOW_UI = 'ui'

/* packages/core/appearance/index.ts constants (copied, not invented). */
const UI_FONTS: readonly UiFont[] = ['inter', 'system', 'serif', 'mono']
const CJK_FONTS: readonly CjkFont[] = ['sans', 'serif', 'kai']
const CODE_FONTS: readonly CodeFont[] = ['geist', 'jetbrains', 'system']
const FONT_SIZES = [12, 13, 14, 15, 16] as const
const DEFAULT_FONT_SIZE = 14
const CONTENT_SIZES = [12, 13, 14, 15, 16, 17, 18] as const

/* appearance-tab.tsx:107-122 name maps; zh-Hans settings.json ui_font / code_font hints. */
const UI_FONT_NAME: Record<UiFont, string> = {
  inter: 'Inter',
  system: 'SF Pro / Segoe UI',
  serif: 'Source Serif 4',
  mono: 'Geist Mono',
}
const UI_FONT_HINT: Record<UiFont, string> = { inter: '默认', system: '系统', serif: '衬线', mono: '等宽' }
const CODE_FONT_NAME: Record<CodeFont, string> = {
  geist: 'Geist Mono',
  jetbrains: 'JetBrains Mono',
  system: 'SF Mono / Consolas',
}
const CODE_FONT_HINT: Record<CodeFont, string> = { geist: '默认', jetbrains: '连字', system: '系统等宽' }
const CJK_FONT_NAME: Record<CjkFont, string> = { sans: '黑体', serif: '宋体', kai: '楷体' }
const CJK_SAMPLE = '永和九年，岁在癸丑'

/* core/appearance UI_FONT_FAMILIES / CJK_FONT_FAMILIES / CODE_FONT_SAMPLE, re-pointed at the
 * tokens Pivot actually defines (multica-tokens.css / tokens.css). No new font protocol. */
const UI_FONT_FAMILY: Record<UiFont, string | undefined> = {
  inter: undefined,
  system: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial',
  serif: 'var(--mc-font-serif)',
  mono: 'var(--mc-font-mono)',
}
const CJK_FONT_FAMILY: Record<CjkFont, string | undefined> = {
  sans: undefined,
  serif: 'var(--mc-font-cjk-serif)',
  kai: 'var(--mc-font-cjk-kai)',
}
const CODE_FONT_FAMILY: Record<CodeFont, string | undefined> = {
  geist: 'var(--mc-font-mono)',
  jetbrains: 'var(--mc-font-mono)',
  system: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace',
}

function modeIcon(choice: ModeChoice): ReactNode {
  if (choice === 'light') return <><Sun size={16} aria-hidden="true" />浅色</>
  if (choice === 'dark') return <><Moon size={16} aria-hidden="true" />深色</>
  return <><Monitor size={16} aria-hidden="true" />跟随系统</>
}

export default function SchemaSettingsPane({ view, dispatch }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  const mode = useSyncExternalStore(subscribeAppearance, getAppearanceMode, getAppearanceMode)
  const { density, reduceMotion, highContrast } = useSyncExternalStore(subscribeAppearance, getDisplayOptions, getDisplayOptions)
  // Font controls are local previews, separate from persistent display preferences.
  const [uiFont, setUiFont] = useState<UiFont>('inter')
  const [uiCjkFont, setUiCjkFont] = useState<CjkFont>('sans')
  const [fontSize, setFontSize] = useState<number>(DEFAULT_FONT_SIZE)
  const [contentFont, setContentFont] = useState<UiFont | typeof FOLLOW_UI>(FOLLOW_UI)
  const [contentCjkFont, setContentCjkFont] = useState<CjkFont | typeof FOLLOW_UI>(FOLLOW_UI)
  const [codeFont, setCodeFont] = useState<CodeFont>('geist')
  const [contentSize, setContentSize] = useState<number | typeof FOLLOW_UI>(FOLLOW_UI)
  const [contentLeading, setContentLeading] = useState<LeadingChoice>('default')

  /* LatinFontSelect / CjkFontSelect option lists (appearance-tab.tsx:1015-1164). */
  const latinOptions = (follow: boolean): AppearanceOption[] => [
    ...(follow ? [{ value: FOLLOW_UI, label: '跟随界面' }] : []),
    ...UI_FONTS.map((id) => ({
      value: id,
      label: UI_FONT_NAME[id],
      family: UI_FONT_FAMILY[id],
      hint: UI_FONT_HINT[id],
    })),
  ]
  const cjkOptions = (follow: boolean): AppearanceOption[] => [
    ...(follow ? [{ value: FOLLOW_UI, label: '跟随界面' }] : []),
    ...CJK_FONTS.map((id) => ({
      value: id,
      label: CJK_FONT_NAME[id],
      family: CJK_FONT_FAMILY[id],
      hint: CJK_SAMPLE,
      group: '内置',
    })),
  ]
  const codeOptions: AppearanceOption[] = CODE_FONTS.map((id) => ({
    value: id,
    label: CODE_FONT_NAME[id],
    family: CODE_FONT_FAMILY[id],
    hint: CODE_FONT_HINT[id],
  }))
  const followUi = contentSize === FOLLOW_UI
  const contentSizeValue = followUi ? fontSize : contentSize
  const sampleFont = contentFont === FOLLOW_UI ? uiFont : contentFont
  const sampleCjk = contentCjkFont === FOLLOW_UI ? uiCjkFont : contentCjkFont
  const sampleStyle: CSSProperties = {
    fontFamily: [UI_FONT_FAMILY[sampleFont], CJK_FONT_FAMILY[sampleCjk]].filter(Boolean).join(', ') || undefined,
    fontSize: `${contentSizeValue}px`,
    lineHeight: contentLeading === 'compact' ? 1.5 : contentLeading === 'relaxed' ? 1.85 : 1.68,
  }

  return (
    <SettingsTab title="外观" description="浅深模式与界面参数。" scope="device">
      <div className="p2-appearance" data-appearance-pane="">
        <SettingsSection title="颜色" description="统一使用黑白中性配色，仅切换浅色与深色模式。" anchor="color" className="p2-appearance__section">
          <SettingsCard>
            <SettingsRow label="模式" description="跟随系统时会随设备的浅深色偏好切换。" anchor="mode">
              <div className="p2-appearance__segmented">
                <SegmentedToggle<ModeChoice>
                  ariaLabel="模式"
                  value={mode}
                  onChange={setAppearanceMode}
                  buttonClassName="mc-segmented__btn--mode"
                  options={[
                    ['light', modeIcon('light')],
                    ['dark', modeIcon('dark')],
                    ['system', modeIcon('system')],
                  ]}
                />
              </div>
            </SettingsRow>
          </SettingsCard>
        </SettingsSection>

        <SettingsSection title="独立窗口" description="将 Pivot 作为独立窗口使用，或安装到桌面与主屏幕。" anchor="install-window" className="p2-appearance__section">
          <InstallWindowRow />
        </SettingsSection>

        {/* Multica InterfaceTextSection (appearance-tab.tsx:809-849). */}
        <SettingsSection title="界面文字" description="菜单、按钮、列表、侧边栏和标题。" anchor="ui-text" className="p2-appearance__section">
          <SettingsCard>
            <SettingsRow label="西文字体" anchor="ui-latin-font">
              <AppearanceSelect
                ariaLabel="西文字体"
                value={uiFont}
                options={latinOptions(false)}
                minMenuWidth={240}
                onChange={(next) => setUiFont(next as UiFont)}
              />
            </SettingsRow>
            <SettingsRow label="中文字体" description="汉字字形；日文、韩文跟着这里走。" anchor="ui-cjk-font">
              <AppearanceSelect
                ariaLabel="中文字体"
                value={uiCjkFont}
                options={cjkOptions(false)}
                minMenuWidth={320}
                onChange={(next) => setUiCjkFont(next as CjkFont)}
              />
            </SettingsRow>
            <SettingsRow label="字号" description="只调整文字大小，间距和布局不变。" anchor="font-size">
              <AppearanceSlider
                label="字号"
                sizes={FONT_SIZES}
                value={fontSize}
                isDefault={fontSize === DEFAULT_FONT_SIZE}
                onChange={setFontSize}
              />
            </SettingsRow>
          </SettingsCard>
        </SettingsSection>

        {/* Multica ContentTextSection (appearance-tab.tsx:897-1011). */}
        <SettingsSection title="内容文字" description="任务描述、评论、对话和文档里的正文。" anchor="content-text" className="p2-appearance__section">
          <SettingsCard>
            <div
              className="mc-appearance-content-sample rich-text-editor p2-appearance__sample"
              data-appearance-content-sample=""
              style={sampleStyle}
            >
              <p>描述和评论需要整段阅读，可以换成更适合阅读的字体；列表和按钮仍然保持紧凑。</p>
            </div>
            <SettingsRow label="西文字体" anchor="content-latin-font">
              <AppearanceSelect
                ariaLabel="西文字体"
                value={contentFont}
                options={latinOptions(true)}
                minMenuWidth={240}
                onChange={(next) => setContentFont(next as UiFont | typeof FOLLOW_UI)}
              />
            </SettingsRow>
            <SettingsRow label="中文字体" description="汉字字形；日文、韩文跟着这里走。" anchor="content-cjk-font">
              <AppearanceSelect
                ariaLabel="中文字体"
                value={contentCjkFont}
                options={cjkOptions(true)}
                minMenuWidth={320}
                onChange={(next) => setContentCjkFont(next as CjkFont | typeof FOLLOW_UI)}
              />
            </SettingsRow>
            <SettingsRow label="代码字体" description="代码块、行内代码和日志。" anchor="code-font">
              <AppearanceSelect
                ariaLabel="代码字体"
                value={codeFont}
                options={codeOptions}
                minMenuWidth={240}
                onChange={(next) => setCodeFont(next as CodeFont)}
              />
            </SettingsRow>
            <SettingsRow label="字号" description="只改内容文字，默认跟随界面。" anchor="content-size">
              <AppearanceSlider
                label="字号"
                sizes={CONTENT_SIZES}
                value={contentSizeValue}
                isDefault={followUi}
                onChange={setContentSize}
              />
            </SettingsRow>
            <SettingsRow label="跟随界面字号" description="关闭后可为正文单独设置字号。" anchor="content-size-follow">
              <McSwitch
                aria-label="跟随界面字号"
                checked={followUi}
                onClick={() => setContentSize(followUi ? fontSize : FOLLOW_UI)}
              />
            </SettingsRow>
            <SettingsRow label="行高" description="正文段落的行间距离。" anchor="content-leading">
              <div className="p2-appearance__segmented">
                <SegmentedToggle<LeadingChoice>
                  ariaLabel="行高"
                  value={contentLeading}
                  onChange={setContentLeading}
                  buttonClassName="px-3 py-1 text-label"
                  options={[
                    ['compact', '紧凑'],
                    ['default', '标准'],
                    ['relaxed', '宽松'],
                  ]}
                />
              </div>
            </SettingsRow>
          </SettingsCard>
        </SettingsSection>

        <SettingsSection title="布局与辅助功能" description="调整信息密度、动效和对比度。" anchor="layout" className="p2-appearance__section">
          <SettingsCard>
            <SettingsRow
              label="信息密度"
              description="调整桌面侧边栏、对话历史和搜索结果的行间距。"
              anchor="density"
            >
              <div className="p2-appearance__segmented">
                <SegmentedToggle<Density>
                  ariaLabel="信息密度"
                  value={density}
                  onChange={(next) => setDisplayOption('density', next)}
                  buttonClassName="px-3 py-1 text-label"
                  options={[
                    ['compact', '紧凑'],
                    ['default', '标准'],
                    ['comfortable', '宽松'],
                  ]}
                />
              </div>
            </SettingsRow>
            <SettingsRow
              label="减少动态效果"
              description="关闭动画和过渡效果。未开启此选项时，仍遵循系统设置。"
              anchor="reduce-motion"
            >
              <McSwitch
                aria-label="减少动态效果"
                checked={reduceMotion}
                onClick={() => setDisplayOption('reduceMotion', !reduceMotion)}
              />
            </SettingsRow>
            <SettingsRow
              label="提高对比度"
              description="次要文字更深，边框更明显。"
              anchor="high-contrast"
            >
              <McSwitch
                aria-label="提高对比度"
                checked={highContrast}
                onClick={() => setDisplayOption('highContrast', !highContrast)}
              />
            </SettingsRow>
          </SettingsCard>
        </SettingsSection>

        {schemaItems.length > 0 ? (
          <SettingsSection title="界面参数" description="由服务端下发的界面参数。" anchor="schema" className="p2-appearance__section">
            <SettingsCard>
              {schemaItems.map((it) => (
                <SettingsRow
                  key={it.key}
                  label={it.schema.title || it.key}
                  description="由服务端下发的界面参数。"
                  anchor={it.key}
                >
                  <input
                    className="settings-row__input p2-input"
                    aria-label={it.schema.title || it.key}
                    defaultValue={String(it.schema.description || '')}
                    onBlur={(e) => void dispatch.saveUiSetting(it.key, { ...it.schema, value: e.target.value })}
                  />
                </SettingsRow>
              ))}
            </SettingsCard>
          </SettingsSection>
        ) : null}
      </div>
    </SettingsTab>
  )
}
