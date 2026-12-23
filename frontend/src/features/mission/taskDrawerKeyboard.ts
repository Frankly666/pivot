export const TASK_DESKTOP_KEYS = '(min-width: 768px) and (pointer: fine)'

const editor = 'input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [data-takeover-terminal]'
const popup = '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], dialog[open], :popover-open'
const openOverlay = ':is([role="dialog"], [role="alertdialog"], [aria-modal="true"], [role="menu"], [role="listbox"], dialog[open], :popover-open)'

/** Desktop details are non-modal. Handle only a spare Escape after the current editor or overlay. */
export function taskDrawerEscape(event: KeyboardEvent, workspace: HTMLElement, drawer: HTMLElement) {
  if (event.key !== 'Escape' || event.defaultPrevented || event.repeat || event.isComposing || event.keyCode === 229) return false
  const doc = workspace.ownerDocument
  const target = event.target
  if (!(target instanceof Element) || (target !== doc.body && !workspace.contains(target)) || target.closest(editor)) return false
  const layer = target.closest(`:is(${popup})`)
  if (layer && layer !== drawer) return false
  // A portal may be visible before it receives focus. It still owns Escape.
  return !Array.from(doc.querySelectorAll(`:is([aria-modal="true"], [role="menu"], [role="listbox"], dialog[open], :popover-open)`))
    .some(el => el !== drawer && !el.closest('[inert], [hidden], [aria-hidden="true"]')
      && el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible')
}

/** Global dialog can lose focus to the board, sidebar or body. Close only when no inner overlay owns Escape. */
export function globalDrawerEscape(event: KeyboardEvent, workspace: HTMLElement, drawer: HTMLElement) {
  if (event.key !== 'Escape' || event.defaultPrevented || event.repeat || event.isComposing || event.keyCode === 229) return false
  const doc = workspace.ownerDocument
  const target = event.target
  if (target instanceof Element) {
    if (target.closest('[data-takeover-terminal]')) return false
    const layer = target.closest(`:is(${popup})`)
    if (layer && layer !== drawer) return false
  }
  return !Array.from(doc.querySelectorAll(openOverlay))
    .some(el => el !== drawer && !el.closest('[inert], [hidden], [aria-hidden="true"]')
      && el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible')
}
