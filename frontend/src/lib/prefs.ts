/** Allowed browser-local preference helper (F3 whitelist). */

const THEME_KEY = 'pivot2.theme'

export type ThemeMode = 'light' | 'dark'

export function loadTheme(): ThemeMode {
  try {
    return window.localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light'
  } catch {
    return 'light'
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
}
