/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-registry__renderers.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:638 (data-act="plus")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Artifact renderers registry with safe generic fallback (02 §3.8, G8-T6). */

import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import type { ArtifactDto } from '../contracts/api'
import type { KernelTransport } from '../lib/transport'

export interface RendererProps {
  readonly artifact: ArtifactDto
  /** Already resolved by transport.resolveHref so the link works under any API base. */
  readonly href?: string
  /** The single network boundary; renderers that read artifact bytes must go through it. */
  readonly transport?: KernelTransport
}

const GenericArtifactCard = lazy(() => import('../features/mission/GenericArtifactCard'))
const ReportArtifactCard = lazy(() => import('../features/mission/ReportArtifactCard'))

export const RENDERERS: Readonly<Record<string, LazyExoticComponent<ComponentType<RendererProps>>>> = {
  report: ReportArtifactCard,
}

export function resolveArtifactRenderer(kind: string): LazyExoticComponent<ComponentType<RendererProps>> {
  return RENDERERS[kind] ?? GenericArtifactCard
}
