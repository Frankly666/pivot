/* SA-45 · Appearance pane remounted into Multica SettingsSection / SettingsCard chrome.
 * Theme cards remain Pivot kernel (six official appearances); Multica AppearanceTab
 * product controls (mode segmented / theme gallery import) are NOT invented here.
 * Provenance chrome: settings-layout.tsx SettingsSection/SettingsCard/SettingsRow.
 */
import type { CSSProperties } from 'react'
import type { ScreenProps } from '../../registry/types'
import type { ThemeMode } from '../../lib/prefs'
import { SettingsCard, SettingsRow, SettingsSection, SettingsTab } from './settingsChrome'

interface ThemeCard {
  readonly name: string
  readonly description: string
  readonly mode: ThemeMode | 'dark-blue' | 'dark-pure' | 'dark-carbon'
  readonly available: boolean
  readonly canvas: string
  readonly ink: string
}

const THEME_CARDS: readonly ThemeCard[] = [
  { name: '浅色·霜玻璃', description: '冷调浅灰画布，轻玻璃质感', mode: 'light-frost', available: true, canvas: 'var(--theme-frost-canvas)', ink: 'var(--theme-frost-ink)' },
  { name: '深色·蓝黑', description: '尚未完成', mode: 'dark-blue', available: false, canvas: 'var(--theme-dark-blue-canvas)', ink: 'var(--theme-dark-blue-ink)' },
  { name: '浅色·白纸', description: '中性白纸，克制的边界线', mode: 'light-paper', available: true, canvas: 'var(--theme-paper-canvas)', ink: 'var(--theme-paper-ink)' },
  { name: '深色·纯黑', description: '尚未完成', mode: 'dark-pure', available: false, canvas: 'var(--theme-dark-pure-canvas)', ink: 'var(--theme-dark-pure-ink)' },
  { name: '浅色·纯白', description: '纯白画布，墨色文字', mode: 'light-pure', available: true, canvas: 'var(--theme-pure-canvas)', ink: 'var(--theme-pure-ink)' },
  { name: '深色·碳黑', description: '尚未完成', mode: 'dark-carbon', available: false, canvas: 'var(--theme-dark-carbon-canvas)', ink: 'var(--theme-dark-carbon-ink)' },
]

function isCurrent(card: ThemeCard, theme: ThemeMode): boolean {
  return card.mode === theme || (card.mode === 'light-frost' && theme === 'light')
}

export default function SchemaSettingsPane({ view, dispatch, theme }: ScreenProps) {
  const schemaItems = view.settings?.ui_schema ?? []
  return (
    <SettingsTab title="外观" description="从六套官方外观里选一套。深色外观尚未完成。" scope="device">
      <SettingsSection title="主题" description="当前可用的浅色外观；深色为占位。" anchor="theme">
        <div className="appearance-grid" role="group" aria-label="外观主题">
          {THEME_CARDS.map((card) => {
            const current = isCurrent(card, theme)
            const style = { background: card.canvas, color: card.ink } as CSSProperties
            return (
              <button
                key={card.name}
                type="button"
                className={`appearance-card${current ? ' is-current' : ''}${card.available ? '' : ' is-disabled'}`}
                disabled={!card.available}
                aria-pressed={card.available ? current : undefined}
                onClick={card.available ? () => dispatch.setTheme(card.mode as ThemeMode) : undefined}
              >
                <span className="appearance-card__preview" style={style} aria-hidden="true">
                  <span className="appearance-card__preview-side" />
                  <span className="appearance-card__preview-title" />
                  <span className="appearance-card__preview-panel" />
                </span>
                <span className="appearance-card__meta">
                  <span className="appearance-card__name">{card.name}</span>
                  {current ? <span className="appearance-card__badge">当前使用</span> : null}
                </span>
                <span className="appearance-card__desc">{card.description}</span>
                <span className="appearance-card__state">{current ? '当前' : card.available ? '可切换' : '尚未完成'}</span>
              </button>
            )
          })}
        </div>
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
