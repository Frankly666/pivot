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
