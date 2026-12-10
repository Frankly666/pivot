/* SA-45 rework · Multica AppearanceTab ColorSection IA.
 * Provenance: packages/views/settings/components/appearance-tab.tsx ColorSection
 * + theme-swatch.tsx ThemeSwatch + common/segmented-toggle.tsx
 * Ban Pivot six-theme card grid. Theme packages = Pivot built-in light themes.
 * Mode dark/system UI present; kernel ThemeMode remains light-only (residual).
 */
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { ChevronDown, FileArchive, FolderInput } from 'lucide-react'
import { Monitor, Moon, Sun } from './multicaModeIcons'
import type { ScreenProps } from '../../registry/types'
import type { ThemeMode } from '../../lib/prefs'
import {
  getAppearanceMode,
  resolveAppearance,
  setAppearanceMode,
  subscribeAppearance,
} from '../../lib/appearance'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'
import { SegmentedToggle } from './SegmentedToggle'
import { McSwitch } from '../../ui/multica-primitives'
import { AppearanceSelect, AppearanceSlider, type AppearanceOption } from './appearanceControls'

type ModeChoice = 'light' | 'dark' | 'system'
type DensityChoice = 'compact' | 'default' | 'comfortable'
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


interface BuiltInTheme {
  readonly id: ThemeMode
  readonly label: string
  readonly tokens: {
    readonly shell: string
    readonly canvas: string
    readonly border: string
    readonly foreground: string
    readonly brand: string
  }
}

/** Pivot built-ins as Multica ThemeSwatch gallery options (not six preview cards). */
const BUILT_IN_THEMES: readonly BuiltInTheme[] = [
  {
    id: 'light-frost',
    label: '霜玻璃',
    tokens: { shell: '#EEF2F7', canvas: '#FAFCFF', border: '#D5E0EE', foreground: '#334155', brand: '#4A90FE' },
  },
  {
    id: 'light-paper',
    label: '白纸',
    tokens: { shell: '#F4F4F5', canvas: '#FCFCFC', border: '#E4E4E7', foreground: '#27272A', brand: '#1B4ED8' },
  },
  {
    id: 'light-pure',
    label: '纯白',
    tokens: { shell: '#F5F5F5', canvas: '#FFFFFF', border: '#E5E5E5', foreground: '#0A0A0A', brand: '#171717' },
  },
]

function normalizeTheme(theme: ThemeMode): ThemeMode {
  return theme === 'light' ? 'light-frost' : theme
}

/** Multica ThemeSwatch: miniature frame / page / ink / brand. */
function ThemeSwatch({ theme, mode }: { readonly theme: BuiltInTheme; readonly mode: ModeChoice }) {
  const dark = mode === 'dark'
  const tokens = dark
    ? {
        shell: '#161A24',
        canvas: '#1C2230',
        border: '#2A3344',
        foreground: '#F1F4F8',
        brand: theme.tokens.brand,
      }
    : theme.tokens
  return (
    <span
      aria-hidden="true"
      data-theme-swatch={theme.id}
      data-swatch-mode={mode === 'system' ? 'light' : mode}
      className="mc-theme-swatch"
      style={{ background: tokens.shell }}
    >
      <span
        className="mc-theme-swatch__page"
        style={{
          background: tokens.canvas,
          boxShadow: `inset 0 0 0 0.5px ${tokens.border}`,
        }}
      >
        <span className="mc-theme-swatch__line" style={{ width: '60%', background: tokens.foreground }} />
        <span className="mc-theme-swatch__line" style={{ width: '40%', background: tokens.brand }} />
      </span>
    </span>
  )
}

function ThemePicker({
  selected,
  mode,
  onChange,
}: {
  readonly selected: BuiltInTheme
  readonly mode: ModeChoice
  readonly onChange: (id: ThemeMode) => void
}) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDoc = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  return (
    <div className="mc-theme-picker" ref={rootRef}>
      <button
        type="button"
        className="mc-theme-picker__trigger"
        aria-label="主题"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="mc-theme-picker__value">
          <ThemeSwatch theme={selected} mode={mode === 'system' ? 'light' : mode} />
          <span className="mc-theme-picker__label">{selected.label}</span>
        </span>
        <ChevronDown size={14} aria-hidden="true" className="mc-theme-picker__chevron" />
      </button>
      {open ? (
        <ul className="mc-theme-picker__menu" role="listbox" aria-label="内置主题">
          <li className="mc-theme-picker__group-label" role="presentation">内置</li>
          {BUILT_IN_THEMES.map((theme) => {
            const active = theme.id === selected.id
            return (
              <li key={theme.id} role="option" aria-selected={active}>
                <button
                  type="button"
                  className={`mc-theme-picker__option${active ? ' is-active' : ''}`}
                  onClick={() => { onChange(theme.id); setOpen(false) }}
                >
                  <ThemeSwatch theme={theme} mode={mode === 'system' ? 'light' : mode} />
                  <span>{theme.label}</span>
                </button>
              </li>
            )
          })}
        </ul>
      ) : null}
    </div>
  )
}

/** Multica OwnThemeRow install affordance (zip/folder pickers; package apply residual). */
function ThemeImportRow() {
  const zipRef = useRef<HTMLInputElement>(null)
  const folderRef = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    folderRef.current?.setAttribute('webkitdirectory', '')
  }, [])
  useEffect(() => {
    if (!open) return
    const onDoc = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  const onPick = (files: FileList | null, kind: 'zip' | 'folder') => {
    setOpen(false)
    if (!files || files.length === 0) return
    setStatus(
      kind === 'zip'
        ? `已选择 ${files[0]?.name ?? '主题.zip'}（自定义主题安装接线未接入内核）`
        : `已选择文件夹（${files.length} 个文件；自定义主题安装接线未接入内核）`,
    )
  }

  return (
    <SettingsRow
      label={
        <span className="mc-settings-row__label-with-badge">
          制作自己的主题
          <span className="mc-settings-badge">Beta</span>
        </span>
      }
      description="在对话或任务里让任意智能体帮你做一个，从 .zip 或文件夹导入主题，或从当前主题的副本开始。"
      anchor="theme-import"
    >
      <div className="mc-theme-import" ref={rootRef}>
        <button
          type="button"
          className="mc-btn mc-btn--outline mc-btn--sm"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          导入主题
          <ChevronDown size={14} aria-hidden="true" />
        </button>
        {open ? (
          <ul className="mc-theme-import__menu" role="menu">
            <li role="none">
              <button type="button" role="menuitem" className="mc-theme-import__item" onClick={() => zipRef.current?.click()}>
                <FileArchive size={16} aria-hidden="true" />
                主题文件（.zip）
              </button>
            </li>
            <li role="none">
              <button type="button" role="menuitem" className="mc-theme-import__item" onClick={() => folderRef.current?.click()}>
                <FolderInput size={16} aria-hidden="true" />
                主题文件夹
              </button>
            </li>
          </ul>
        ) : null}
        <input
          ref={zipRef}
          type="file"
          accept=".zip,application/zip"
          className="sr-only"
          aria-label="主题文件（.zip）"
          onChange={(event) => {
            onPick(event.target.files, 'zip')
            event.target.value = ''
          }}
        />
        <input
          ref={folderRef}
          type="file"
          multiple
          className="sr-only"
          aria-label="主题文件夹"
          onChange={(event) => {
            onPick(event.target.files, 'folder')
            event.target.value = ''
          }}
        />
        {status ? <p className="mc-theme-import__status" role="status">{status}</p> : null}
      </div>
    </SettingsRow>
  )
}

/* donor appearance-tab.tsx:218-220：<Sun className="size-3.5" /> / <Moon …/> / <Monitor …/>，来自 @multica/ui/icons。 */
function modeIcon(choice: ModeChoice): ReactNode {
  if (choice === 'light') return <><Sun className="size-3.5" />浅色</>
  if (choice === 'dark') return <><Moon className="size-3.5" />深色</>
  return <><Monitor className="size-3.5" />跟随系统</>
}

export default function SchemaSettingsPane({ view, dispatch, theme }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  const normalized = normalizeTheme(theme)
  const selected = useMemo(
    () => BUILT_IN_THEMES.find((t) => t.id === normalized) ?? BUILT_IN_THEMES[0],
    [normalized],
  )
  /* Mode lives in lib/appearance.ts (localStorage `pivot2.appearanceMode`), not in this
   * component: it is read before the first paint by index.html and survives a reload. */
  const mode = useSyncExternalStore(subscribeAppearance, getAppearanceMode, getAppearanceMode)
  /* "跟随系统" is resolved against prefers-color-scheme, never pinned to light. */
  const appliedMode = resolveAppearance(mode)
  // Multica appearance defaults; local-only (no Pivot appearance store to persist into).
  const [density, setDensity] = useState<DensityChoice>('default')
  const [reduceMotion, setReduceMotion] = useState(false)
  const [highContrast, setHighContrast] = useState(false)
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

  return (
    <SettingsTab title="外观" description="颜色、主题与界面参数。" scope="device">
      <SettingsSection title="颜色" anchor="color">
        <SettingsCard>
          <SettingsRow label="模式" anchor="mode">
            <div role="group" aria-label="模式">
              <SegmentedToggle<ModeChoice>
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
          <SettingsRow label="主题" description="全局的颜色、边框、阴影和圆角。" anchor="theme">
            <div className="mc-theme-row">
              <ThemePicker
                selected={selected}
                mode={appliedMode}
                onChange={(id) => dispatch.setTheme(id)}
              />
              <button type="button" className="mc-btn mc-btn--outline mc-btn--sm" disabled title="主题商店未接入">
                管理
              </button>
            </div>
          </SettingsRow>
          <ThemeImportRow />
        </SettingsCard>
      </SettingsSection>

      {/* Multica InterfaceTextSection (appearance-tab.tsx:809-849). */}
      <SettingsSection title="界面文字" description="菜单、按钮、列表、侧边栏和标题。" anchor="ui-text">
        <SettingsCard>
          <SettingsRow label="西文字体" anchor="ui-latin-font">
            <AppearanceSelect
              ariaLabel="西文字体"
              value={uiFont}
              options={latinOptions(false)}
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
      <SettingsSection title="内容文字" description="任务描述、评论、对话和文档里的正文。" anchor="content-text">
        <SettingsCard>
          <div
            className="mc-appearance-content-sample rich-text-editor bg-page-canvas px-4 py-3.5 text-body"
            data-appearance-content-sample=""
          >
            <p>描述和评论需要整段阅读，可以换成更适合阅读的字体；列表和按钮仍然保持紧凑。</p>
          </div>
          <SettingsRow label="西文字体" anchor="content-latin-font">
            <AppearanceSelect
              ariaLabel="西文字体"
              value={contentFont}
              options={latinOptions(true)}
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
          <SettingsRow label="跟随界面字号" anchor="content-size-follow">
            <McSwitch
              aria-label="跟随界面字号"
              checked={followUi}
              onClick={() => setContentSize(followUi ? fontSize : FOLLOW_UI)}
            />
          </SettingsRow>
          <SettingsRow label="行高" anchor="content-leading">
            <div role="group" aria-label="行高">
              <SegmentedToggle<LeadingChoice>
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

      {/* Multica LayoutSection (appearance-tab.tsx:1166-1217). Local display state only:
        * Pivot has no appearance store, so density / reduce-motion / contrast are not persisted. */}
      <SettingsSection title="布局与辅助功能" anchor="layout">
        <SettingsCard>
          <SettingsRow
            label="信息密度"
            description="任务列表、搜索结果和侧边栏的行高，以及看板的间距。"
            anchor="density"
          >
            <div role="group" aria-label="信息密度">
              <SegmentedToggle<DensityChoice>
                value={density}
                onChange={setDensity}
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
              onClick={() => setReduceMotion((v) => !v)}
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
              onClick={() => setHighContrast((v) => !v)}
            />
          </SettingsRow>
        </SettingsCard>
      </SettingsSection>

      {schemaItems.length > 0 ? (
        <SettingsSection title="界面参数" description="由服务端下发的界面参数。" anchor="schema">
          <SettingsCard>
            {schemaItems.map((it) => (
              <SettingsRow
                key={it.key}
                label={it.schema.title || it.key}
                description="由服务端下发的界面参数。"
                anchor={it.key}
              >
                <input
                  className="settings-row__input"
                  aria-label={it.schema.title || it.key}
                  defaultValue={String(it.schema.description || '')}
                  onBlur={(e) => void dispatch.saveUiSetting(it.key, { ...it.schema, value: e.target.value })}
                />
              </SettingsRow>
            ))}
          </SettingsCard>
        </SettingsSection>
      ) : null}
    </SettingsTab>
  )
}

