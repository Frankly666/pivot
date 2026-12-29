import { useCallback, useEffect, useRef, useState } from 'react'

/** Episode 025 · Intent-based hover delay timings. */
export const HOVER_TIMING = {
  /** First tooltip / light hover in a group (300-500ms). */
  initialDelayMs: 450,
  /** Adjacent switch within a warmed group. */
  warmSwitchMs: 0,
  /** Window after leaving a group before warm state cools down. */
  warmCooldownMs: 400,
  /** Leave buffer before closing popups / preview cards (150-300ms). */
  closeBufferMs: 220,
  /** Heavy preview card delay (500ms+). */
  previewDelayMs: 520,
  /** Cascading menu sibling hover guard (150-250ms). */
  cascadeDelayMs: 180,
} as const

type GroupState = {
  active: boolean
  coolTimer: number | null
  closeFn: (() => void) | null
}

const groups = new Map<string, GroupState>()

function getGroup(groupId: string): GroupState {
  let state = groups.get(groupId)
  if (!state) {
    state = { active: false, coolTimer: null, closeFn: null }
    groups.set(groupId, state)
  }
  return state
}

function clearCool(state: GroupState) {
  if (state.coolTimer !== null) {
    window.clearTimeout(state.coolTimer)
    state.coolTimer = null
  }
}

/**
 * Episode 025 · Group warm-start hover controller.
 * First item waits `delayMs` (default 450ms; pass 520ms for heavy preview cards).
 * While the group stays warm (400ms after leaving), adjacent items open in 0ms.
 */
export function useHoverGroup(
  groupId: string,
  options?: {
    delayMs?: number
    closeBufferMs?: number
    cooldownMs?: number
  },
) {
  const delayMs = options?.delayMs ?? HOVER_TIMING.initialDelayMs
  const closeBufferMs = options?.closeBufferMs ?? HOVER_TIMING.closeBufferMs
  const cooldownMs = options?.cooldownMs ?? HOVER_TIMING.warmCooldownMs

  const [open, setOpen] = useState(false)
  const openTimer = useRef<number | null>(null)
  const closeTimer = useRef<number | null>(null)
  const mounted = useRef(true)

  const clearTimers = useCallback(() => {
    if (openTimer.current !== null) {
      window.clearTimeout(openTimer.current)
      openTimer.current = null
    }
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current)
      closeTimer.current = null
    }
  }, [])

  const forceClose = useCallback(() => {
    clearTimers()
    if (mounted.current) setOpen(false)
  }, [clearTimers])

  const enter = useCallback(() => {
    clearTimers()
    const group = getGroup(groupId)
    clearCool(group)
    if (group.active) {
      if (group.closeFn && group.closeFn !== forceClose) group.closeFn()
      group.closeFn = forceClose
      setOpen(true)
      return
    }
    openTimer.current = window.setTimeout(() => {
      openTimer.current = null
      const current = getGroup(groupId)
      if (current.closeFn && current.closeFn !== forceClose) current.closeFn()
      current.active = true
      current.closeFn = forceClose
      if (mounted.current) setOpen(true)
    }, delayMs)
  }, [clearTimers, delayMs, forceClose, groupId])

  const leave = useCallback(() => {
    if (openTimer.current !== null) {
      window.clearTimeout(openTimer.current)
      openTimer.current = null
    }
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    closeTimer.current = window.setTimeout(() => {
      closeTimer.current = null
      if (mounted.current) setOpen(false)
      const group = getGroup(groupId)
      if (group.closeFn === forceClose) {
        group.closeFn = null
        clearCool(group)
        group.coolTimer = window.setTimeout(() => {
          group.active = false
          group.coolTimer = null
        }, cooldownMs)
      }
    }, closeBufferMs)
  }, [closeBufferMs, cooldownMs, forceClose, groupId])

  const cancelClose = useCallback(() => {
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current)
      closeTimer.current = null
    }
    clearCool(getGroup(groupId))
  }, [groupId])

  const closeNow = useCallback(() => {
    clearTimers()
    setOpen(false)
    const group = getGroup(groupId)
    if (group.closeFn === forceClose) group.closeFn = null
  }, [clearTimers, forceClose, groupId])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      clearTimers()
      const group = groups.get(groupId)
      if (group && group.closeFn === forceClose) group.closeFn = null
    }
  }, [clearTimers, forceClose, groupId])

  return { open, enter, leave, cancelClose, closeNow } as const
}

/** Test utility to reset warm state across groups between test cases. */
export function resetHoverGroupsForTest(): void {
  for (const state of groups.values()) clearCool(state)
  groups.clear()
}
