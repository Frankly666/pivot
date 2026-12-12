import type { AttachmentDto } from '../../contracts/api'

interface Draft {
  text: string
  files: readonly AttachmentDto[]
  error: string
  sending: boolean
  uploading: boolean
}
const empty: Draft = { text: '', files: [], error: '', sending: false, uploading: false }

/** Per-workspace memory only. Async completions update the originating task even
 * after navigation, and never erase edits made while the request was in flight. */
export function createChatDrafts() {
  const entries = new Map<string, Draft>()
  const listeners = new Set<() => void>()
  const read = (key: string) => entries.get(key) ?? empty
  const update = (key: string, patch: Partial<Draft>) => {
    const next = { ...read(key), ...patch }
    if (!next.text && !next.files.length && !next.error && !next.uploading && !next.sending) entries.delete(key)
    else entries.set(key, next)
    listeners.forEach((listener) => listener())
  }
  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  }
  async function send(key: string, submit: (text: string, handles: string[]) => Promise<unknown>) {
    const draft = read(key)
    if (draft.sending || draft.uploading || !draft.text.trim()) return
    update(key, { sending: true, error: '' })
    try {
      await submit(draft.text.trim(), draft.files.map((file) => file.handle))
      update(key, { sending: false, files: [], text: read(key).text === draft.text ? '' : read(key).text })
    } catch (cause) {
      update(key, { sending: false, error: cause instanceof Error ? cause.message : '发送失败，请重试' })
    }
  }
  return { read, update, subscribe, send }
}
