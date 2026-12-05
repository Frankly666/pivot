/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-registry__screens.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:240 (data-act="scratch-to-composer")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Screens registry: AppShell only reads this list (F2 enforced). */

import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import type { ConsoleState } from '../lib/store'
import type { ScreenProps } from './types'

export interface ScreenEntry {
  readonly id: string
  readonly title: string
  readonly mount: LazyExoticComponent<ComponentType<ScreenProps>>
  readonly visible: (ctx: ConsoleState) => boolean
}

export const SCREENS: readonly ScreenEntry[] = [
  {
    id: 'console',
    title: '总控台',
    mount: lazy(() => import('../features/mission/MissionControlStage')),
    visible: () => true,
  },
]
