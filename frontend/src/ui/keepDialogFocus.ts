import type { KeyboardEvent } from 'react'

/** Keep tab navigation inside a modal, including after results or expanded
 * projects change. Never trap keys used to compose Chinese text. */
export function keepDialogFocus(event: KeyboardEvent<HTMLElement>) {
  if (event.key !== 'Tab' || event.nativeEvent.isComposing || event.defaultPrevented) return
  const focusable = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
    'button:enabled, input:enabled, textarea:enabled, select:enabled, a[href], [tabindex="0"]',
  )).filter(el => el.tabIndex >= 0 && !el.closest('[inert]') && el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden')
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (!first || !last) return
  if (document.activeElement === (event.shiftKey ? first : last)) {
    event.preventDefault()
    const target = event.shiftKey ? last : first
    target.focus()
  }
}
