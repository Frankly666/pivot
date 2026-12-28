/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-main.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import './features/settings/installWindow'
import { enabled } from './features/onboarding/access'
import { lazy, Suspense, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@mantine/core/styles/baseline.css'
import '@mantine/core/styles/global.css'
/* donor globals.css:634-636 declares the cascade layer order before any @layer
 * block. Vite hoists @import rules from multica-port.css to the top of the
 * bundled stylesheet, which would otherwise make `utilities` the FIRST layer
 * (losing to the donor's @layer base preflight). Keep the statement verbatim
 * in this entry stylesheet so it precedes every @layer block. */
import './styles/multica-layer-order.css'
import './styles/tokens.css'
import './styles/shell.css'
import './styles/layout-tokens.css'
import './styles/mission.css'
import './styles/board-motion.css'
import './styles/dialogue-motion.css'
import './styles/design-system.css'
/* SA-47 · Multica ui tokens + shared primitives + shell token deepening (additive). */
import './styles/multica-tokens.css'
import './styles/multica-primitives.css'
import './styles/multica-shell.css'
import './styles/multica-shell-deepen.css'
/* SA-44 · vendor Multica port (right drawer / activity). */
import './vendor/multica/multica-port.css'
/* Appearance mode · `.dark` mapping onto the existing Multica dark tokens (last, so it wins). */
import './styles/appearance-mode.css'
/* P0 native-chat donor styles (HEAD 29a39828), last so donor
 * utilities win inside the chat host only. native-chat.generated.css is
 * the donor's own Tailwind 4 output for the vendored native-chat tree, scoped
 * by tailwind.orca.config.js (`important` = chat host selector); checked in so
 * builds don't rescan 33k read-only donor files. The utility tail and donor
 * rules load with the composer, while the critical theme/base remains here.
 * Regenerate with scripts/native-chat-tailwind-generate.mjs from tailwind.orca.entry.css. */
import './styles/orca-native-chat.critical.css'
import './styles/workspace.css'
import { AppShell } from './features/shell/AppShell'
import { applyAppearance, getAppearanceMode, watchAppearance } from './lib/appearance'
import { mountDiscoveredExtensions } from './registry/extensions'
import { SurfacePlaceholder } from './ui/SurfacePlaceholder'
import './styles/desktop-palette.css'
import './styles/mobile-toolbox-controls.css'
import './styles/materials.css'
import './styles/product-system.css'

/* Appearance mode: repaint now, then follow the OS colour scheme and other tabs. */
applyAppearance(getAppearanceMode())
watchAppearance()
mountDiscoveredExtensions()

// Set by the actual loaded entry, not from an HTTP status response.
const builtRelease = import.meta.env.VITE_PIVOT_BUILD_ID
if (typeof builtRelease === 'string' && /^[0-9a-f]{40}$/.test(builtRelease)) {
  document.documentElement.dataset.pivotBuild = builtRelease
}

const Onboarding = lazy(() => import('./features/onboarding/Onboarding'))

async function boot() {
  if (import.meta.env.DEV && typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('demo') === '1') {
    const { installDemoFixtures } = await import('./dev/demoFixtures')
    installDemoFixtures()
  }
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      {enabled() ? <Suspense fallback={<SurfacePlaceholder variant="settings" label="正在加载引导…" />}><Onboarding /></Suspense> : <AppShell />}
    </StrictMode>,
  )
}

void boot()
