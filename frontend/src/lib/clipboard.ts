/** Shared clipboard write with a DOM fallback for insecure origins. No persistence, no toasts. */
export async function copyText(text: string): Promise<void> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text)
    return
  }
  if (typeof document === 'undefined') throw new Error('无法复制')
  const field = document.createElement('textarea')
  field.value = text
  field.setAttribute('readonly', '')
  field.style.position = 'fixed'
  field.style.opacity = '0'
  document.body.appendChild(field)
  field.select()
  const ok = document.execCommand?.('copy')
  document.body.removeChild(field)
  if (!ok) throw new Error('无法复制')
}

/** The 120ms family, shared by every copy acknowledgement in the dialogue layer. */
export const COPY_FEEDBACK_MS = 1200
