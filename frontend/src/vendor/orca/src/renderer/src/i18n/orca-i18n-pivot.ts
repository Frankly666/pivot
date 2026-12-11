/* P0 dialog-orca · Orca i18n with the Pivot2 host's catalog loading only.
 *
 * Orca HEAD 29a39828 `i18n/i18n.ts` loads locale catalogs with `?url` + fetch
 * (Electron-only) and registers `initReactI18next`, which would pull a second
 * React into the lazy stage chunk. Pivot2 has no Electron protocol, so the same
 * `createOrcaI18n` / `translate()` / `i18n` API is kept verbatim, but catalogs
 * are added to the instance in memory (OrcaChatTranscript.tsx imports zh.json).
 * No other i18n behaviour, keys or copy is changed.
 */
import enRuntimeRequired from './en-runtime-required.json'
import { createOrcaI18n } from '../../../shared/i18n/orca-i18n-instance'

const orcaI18n = createOrcaI18n({
  loadCatalog: () => undefined,
  englishResources: enRuntimeRequired,
  initOptions: { react: { useSuspense: false } }
})

export const i18n = orcaI18n.i18n
export const translate = orcaI18n.translate

