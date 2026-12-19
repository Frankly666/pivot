import { browserPreferences } from '../../lib/prefs'
import { firstGap, type Facts } from './Setup'
import { lastStop } from './Tour'

export type Progress = { step: number, stop: number, paused: boolean }
export const empty = { step: 0, stop: 0, paused: false }

export function restore(key: string, facts: Facts): Progress {
  try {
    const saved = JSON.parse(browserPreferences.read(key) || 'null')
    if (saved && Number.isInteger(saved.step) && saved.step >= 0 && saved.step <= 7 &&
        Number.isInteger(saved.stop) && saved.stop >= 0 && saved.stop <= lastStop && typeof saved.paused === 'boolean') return saved
  } catch { /* Ignore invalid local preferences. */ }
  if (facts.existing || facts.model.verified_at || facts.nodes.nodes.total) return { ...empty, step: firstGap(facts), paused: true }
  return { ...empty, step: 3 }
}
