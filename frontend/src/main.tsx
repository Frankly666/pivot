/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-main.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@mantine/core/styles.css'
import './styles/tokens.css'
import './styles/shell.css'
import './styles/layout-tokens.css'
import './styles/mission.css'
import './styles/board-motion.css'
import './styles/dialogue-motion.css'
import './styles/model-settings.css'
import './styles/design-system.css'
/* SA-47 · Multica ui tokens + shared primitives + shell token deepening (additive). */
import './styles/multica-tokens.css'
import './styles/multica-primitives.css'
import './styles/multica-shell.css'
import './styles/multica-shell-deepen.css'
/* ui-orca-left-sidebar-1610 · Orca 窄栏 + 展开侧栏（全部规则限定在左侧栏宿主）。 */
import './styles/orca-left-rail.css'
/* SA-44 · vendor Multica port (right drawer / activity). */
import './vendor/multica/multica-port.css'
/* SA-45 · Multica full-page settings. */
import './styles/settings-multica.css'
/* ui-orca-settings-1610 · Orca settings appearance, scoped to [data-orca-settings] /
 * [data-orca-settings-dialog]. Loaded last so its host-scoped rules win over the
 * Multica recipes without introducing any global Tailwind / theme layer. */
import './styles/orca-settings-modal.css'
/* SA-46 · Multica in-shell worker CollectionPage. */
import './styles/worker-multica.css'
/* Appearance mode · `.dark` mapping onto the existing Multica dark tokens (last, so it wins). */
import './styles/appearance-mode.css'
/* Vendored agents settings: Tailwind utilities + its own light/dark tokens, scoped to the pane. */
import './styles/orca-agents.css'
import { MantineProvider } from '@mantine/core'
import { AppShell } from './features/shell/AppShell'
import { pivotTheme } from './theme/pivotTheme'
import { applyAppearance, getAppearanceMode, watchAppearance } from './lib/appearance'

/* Appearance mode: repaint now, then follow the OS colour scheme and other tabs. */
applyAppearance(getAppearanceMode())
watchAppearance()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MantineProvider theme={pivotTheme}>
      <AppShell />
    </MantineProvider>
  </StrictMode>,
)
