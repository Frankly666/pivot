/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__prefs.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Allowed browser-local preference helper (F3 whitelist). */

import { applyAppearance, getAppearanceMode } from './appearance'

const THEME_KEY = 'pivot2.theme'

/** Three switchable light themes. `light` is kept as the legacy alias for frost. */
export type ThemeMode = 'light-frost' | 'light-paper' | 'light-pure' | 'light'

/** Old `dark` (and any unknown value) migrates to frost; no dark token switching. */
export function loadTheme(): ThemeMode {
  try {
    const stored = window.localStorage.getItem(THEME_KEY)
    if (stored === 'light-paper' || stored === 'light-pure') return stored
    if (stored === 'light') return 'light'
    return 'light-frost'
  } catch {
    return 'light-frost'
  }
}

export function applyTheme(theme: ThemeMode): void {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = theme
  }
  try {
    window.localStorage.setItem(THEME_KEY, theme)
  } catch {
    // ignore storage quota
  }
  // The colour scheme above is always one of the three light sets; the saved
  // light/dark mode is a separate axis and must survive this call.
  applyAppearance(getAppearanceMode())
}
