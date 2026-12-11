/* Pivot2 vendor bridge for Orca's renderer i18n entry point.
 * Orca: src/renderer/src/i18n/i18n.ts
 * The Electron catalog loader (initReactI18next, locale JSON URLs, plugin language packs) is
 * not wired here; Pivot2 has no Electron/i18n provider. Orca's own copy falls through to the
 * English literal passed as the second argument of every t()/translate() call, which is what
 * the vendored settings UI displays. No copy is rewritten. */
import type { i18n as I18nInstance, TOptions } from 'i18next'

import { advanceTranslationResourceVersion, getTranslationResourceVersion } from './translation-resource-version'

export function getTranslationScope(): string {
  return `pivot2\0en\0${getTranslationResourceVersion()}`
}

export function subscribeTranslationScope(): () => void {
  return () => {}
}

/** Orca's translate() signature; interpolation of Orca's {{...}} placeholders. */
export function translate(_key: string, fallback: string, options?: TOptions): string {
  if (!options) return fallback
  const values = (options as Record<string, unknown>) ?? {}
  return fallback.replace(/\{\{(\w+)\}\}/g, (match, name: string) =>
    name in values ? String(values[name]) : match,
  )
}

export function getIntlLocale(): string {
  return typeof navigator !== 'undefined' && navigator.language ? navigator.language : 'en-US'
}

export function getIntlLocaleForCopy(): string {
  return 'en'
}

export function loadRendererUiLanguage(): Promise<string> {
  return Promise.resolve('en')
}

export function setRendererUiLanguage(): Promise<void> {
  return Promise.resolve()
}

export function setRendererPluginLanguagePacks(): void {}

export function advanceRendererTranslationResources(): void {
  advanceTranslationResourceVersion()
}

/** Minimal i18n object: vendored modules read language / getResourceBundle in catalog builders,
 * and react-i18next's <Trans i18n={...}> expects the i18next instance shape. */
export const i18n = {
  isInitialized: false,
  language: 'en',
  getResource: (): string | undefined => undefined,
  getResourceBundle: (): Record<string, string> | undefined => undefined,
} as unknown as I18nInstance
