/* SA-45 rework · Multica AppearanceTab ColorSection IA.
 * Provenance: packages/views/settings/components/appearance-tab.tsx ColorSection
 * + theme-swatch.tsx ThemeSwatch + common/segmented-toggle.tsx
 * Ban Pivot six-theme card grid. Theme packages = Pivot built-in light themes.
 * Mode dark/system UI present; kernel ThemeMode remains light-only (residual).
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ChevronDown, FileArchive, FolderInput, Monitor, Moon, Sun } from 'lucide-react'
import type { ScreenProps } from '../../registry/types'
import type { ThemeMode } from '../../lib/prefs'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'
import { SegmentedToggle } from './SegmentedToggle'

type ModeChoice = 'light' | 'dark' | 'system'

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
      description="从 .zip 或文件夹导入主题，或从当前主题的副本开始。自定义主题安装接线仍是 residual。"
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

function modeIcon(choice: ModeChoice): ReactNode {
  if (choice === 'light') return <><Sun aria-hidden="true" size={14} />浅色</>
  if (choice === 'dark') return <><Moon aria-hidden="true" size={14} />深色</>
  return <><Monitor aria-hidden="true" size={14} />跟随系统</>
}

export default function SchemaSettingsPane({ view, dispatch, theme }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  const normalized = normalizeTheme(theme)
  const selected = useMemo(
    () => BUILT_IN_THEMES.find((t) => t.id === normalized) ?? BUILT_IN_THEMES[0],
    [normalized],
  )
  const [mode, setMode] = useState<ModeChoice>('light')
  const appliedMode: ModeChoice = mode === 'system' ? 'light' : mode

  return (
    <SettingsTab title="外观" description="颜色、主题与界面参数。" scope="device">
      <SettingsSection title="颜色" anchor="color">
        <SettingsCard>
          <SettingsRow label="模式" anchor="mode">
            <div role="group" aria-label="模式">
              <SegmentedToggle<ModeChoice>
                value={mode}
                onChange={setMode}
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

