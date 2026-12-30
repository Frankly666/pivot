export type StageWidthMode = 'standard' | 'wide' | 'custom'

export interface StageWidthPref {
  readonly mode: StageWidthMode
  readonly customWidth?: number
}

export const STAGE_WIDTH_STORAGE_KEY = 'pivot.globalStage.width.v1'
const DESKTOP_BREAKPOINT = 901
const MIN_STAGE_WIDTH = 560

function finiteWidth(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function normalizePref(value: unknown): StageWidthPref {
  if (!value || typeof value !== 'object') return { mode: 'standard' }
  const candidate = value as { mode?: unknown; customWidth?: unknown }
  if (candidate.mode === 'wide') return { mode: 'wide' }
  if (candidate.mode === 'custom') {
    const customWidth = finiteWidth(candidate.customWidth)
    return customWidth === undefined ? { mode: 'standard' } : { mode: 'custom', customWidth }
  }
  return { mode: 'standard' }
}

export function readStageWidthPref(): StageWidthPref {
  try {
    if (typeof localStorage === 'undefined') return { mode: 'standard' }
    return normalizePref(JSON.parse(localStorage.getItem(STAGE_WIDTH_STORAGE_KEY) ?? 'null'))
  } catch {
    return { mode: 'standard' }
  }
}

export function writeStageWidthPref(pref: StageWidthPref): void {
  try {
    if (typeof localStorage === 'undefined') return
    localStorage.setItem(STAGE_WIDTH_STORAGE_KEY, JSON.stringify(normalizePref(pref)))
  } catch {
    // Storage can be disabled in private browsing and test environments.
  }
}

function availableWidth(viewportWidth: number, sidebarWidth = 240): number {
  const viewport = Math.max(0, Number.isFinite(viewportWidth) ? viewportWidth : 0)
  const sidebar = Number.isFinite(sidebarWidth) ? Math.max(0, sidebarWidth) : 240
  return Math.max(MIN_STAGE_WIDTH, viewport - (viewport >= DESKTOP_BREAKPOINT ? sidebar : 32))
}

export function clampStageWidthPx(width: number, viewportWidth: number, sidebarWidth = 240): number {
  const available = availableWidth(viewportWidth, sidebarWidth)
  const upper = Math.min(1240, Math.max(MIN_STAGE_WIDTH, available - 28))
  const value = Number.isFinite(width) ? width : MIN_STAGE_WIDTH
  return Math.round(Math.min(upper, Math.max(MIN_STAGE_WIDTH, value)))
}

export function resolveStageWidthPx(pref: StageWidthPref, viewportWidth: number, sidebarWidth = 240): number {
  const available = availableWidth(viewportWidth, sidebarWidth)
  const standard = Math.min(860, Math.max(740, Math.round(viewportWidth * 0.6)))
  const wide = Math.min(1140, Math.max(MIN_STAGE_WIDTH, available - 36))
  if (pref.mode === 'wide') return wide
  if (pref.mode === 'custom') return clampStageWidthPx(pref.customWidth ?? standard, viewportWidth, sidebarWidth)
  return standard
}

export function toggleStageWidthMode(pref: StageWidthPref): StageWidthPref {
  return pref.mode === 'wide' ? { mode: 'standard' } : { mode: 'wide' }
}
