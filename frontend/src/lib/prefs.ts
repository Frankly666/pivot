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

export function paintTheme(theme: ThemeMode): void {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = theme
  }
  applyAppearance(getAppearanceMode())
}

export function applyTheme(theme: ThemeMode): void {
  paintTheme(theme)
  try {
    window.localStorage.setItem(THEME_KEY, theme)
  } catch {
    // ignore storage quota
  }
}

/** Keep transient space and draft state scoped to this browser tab. */
export const tabState = {
  getItem(key: string) { try { return sessionStorage.getItem(key) } catch { return null } },
  setItem(key: string, value: string) { try { sessionStorage.setItem(key, value) } catch { /* storage unavailable */ } },
  removeItem(key: string) { try { sessionStorage.removeItem(key) } catch { /* storage unavailable */ } },
}

export const browserPreferences = {
  keys(prefix: string) { return Object.keys(window.localStorage).filter(key => key.startsWith(prefix)) },
  remove(key: string) { window.localStorage.removeItem(key) },
  read(key: string) { return window.localStorage.getItem(key) },
  write(key: string, value: string) { window.localStorage.setItem(key, value) },
}
