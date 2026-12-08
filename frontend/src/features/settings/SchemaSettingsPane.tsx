/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__settings__SchemaSettingsPane.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:573 (data-act="locate")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { CSSProperties } from 'react'
import type { ScreenProps } from '../../registry/types'
import type { ThemeMode } from '../../lib/prefs'

interface ThemeCard {
  readonly name: string
  readonly description: string
  readonly mode: ThemeMode | 'dark-blue' | 'dark-pure' | 'dark-carbon'
  readonly available: boolean
  /** Paint used for the preview swatch; light previews use their own canvas solid. */
  readonly canvas: string
  readonly ink: string
}

/* Six official appearances in a 2×3 grid; the three dark ones are display-only. */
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
    <div>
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
