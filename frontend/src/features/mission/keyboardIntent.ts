/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__CardSheet.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:903 (data-act="close-detail")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Pure keyboard decisions for the composer and the confirmation sheet (no DOM required). */

export interface EnterKeyState {
  readonly key: string
  readonly shiftKey: boolean
  readonly ctrlKey: boolean
  readonly metaKey: boolean
  readonly repeat: boolean
}

export interface EnterIntent {
  readonly prevent: boolean
  readonly submit: boolean
}

const NOT_ENTER: EnterIntent = { prevent: false, submit: false }

/**
 * Desktop: plain Enter sends. Coarse pointer (touch): Ctrl/Cmd+Enter sends.
 * Shift+Enter always inserts a newline; a held-down Enter never submits twice.
 */
export function composerEnterIntent(event: EnterKeyState, touch: boolean): EnterIntent {
  if (event.key !== 'Enter' || event.shiftKey) return NOT_ENTER
  const accelerated = event.ctrlKey || event.metaKey
  if (touch ? !accelerated : accelerated) return NOT_ENTER
  return { prevent: true, submit: !event.repeat }
}

export interface SheetKeyState {
  readonly key: string
  readonly repeat: boolean
  readonly isComposing: boolean
  readonly composing: boolean
  readonly keyCode: number
}

export interface SheetKeyIntent {
  readonly prevent: boolean
  readonly submit: boolean
  readonly close: boolean
}

const NO_SHEET_ACTION: SheetKeyIntent = { prevent: false, submit: false, close: false }

export interface PlainEnterState {
  readonly key: string
  readonly shiftKey: boolean
  readonly repeat: boolean
  readonly isComposing: boolean
  readonly composing?: boolean
  readonly keyCode: number
}

/** Unified send rule: Enter submits, Shift+Enter inserts a newline, IME and repeats are ignored. */
export function isPlainEnterSubmit(event: PlainEnterState): boolean {
  return event.key === 'Enter'
    && !event.shiftKey
    && !event.repeat
    && !event.isComposing
    && !event.composing
    && event.keyCode !== 229
}

/** Full IME guard (native flag + composition ref + keyCode 229), offline draft, no repeat submits. */
export function sheetKeyIntent(event: SheetKeyState, connected: boolean): SheetKeyIntent {
  if (event.isComposing || event.composing || event.keyCode === 229) return NO_SHEET_ACTION
  if (event.key === 'Escape') return { prevent: true, submit: false, close: true }
  if (event.key !== 'Enter') return NO_SHEET_ACTION
  return { prevent: true, submit: connected && !event.repeat, close: false }
}
