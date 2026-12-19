import { tabState } from '../../lib/prefs'
import type { AttachmentDto } from '../../contracts/api'

interface Draft {
  text: string
  files: readonly AttachmentDto[]
  error: string
  uploading: boolean
}
const empty: Draft = { text: '', files: [], error: '', uploading: false }

/** Per-workspace state. Async completions update the originating task even
 * after navigation, and never erase edits made while the request was in flight. */
export function createChatDrafts(prefix?: string) {
  const entries = new Map<string, Draft>()
  const listeners = new Set<() => void>()
  const read = (key: string) => {
    if (prefix && !entries.has(key)) {
      const stored = tabState.getItem(prefix + key)
      if (stored) {
        try {
          const { text, files } = JSON.parse(stored)
          if (typeof text === 'string' && Array.isArray(files)) entries.set(key, { ...empty, text, files })
        } catch { tabState.removeItem(prefix + key) }
      }
    }
    return entries.get(key) ?? empty
  }
  const update = (key: string, patch: Partial<Draft>) => {
    const next = { ...read(key), ...patch }
    if (!next.text && !next.files.length && !next.error && !next.uploading) entries.delete(key)
    else entries.set(key, next)
    if (prefix) {
      if (next.text || next.files.length) tabState.setItem(prefix + key, JSON.stringify({ text: next.text, files: next.files }))
      else tabState.removeItem(prefix + key)
    }
    listeners.forEach((listener) => listener())
  }
  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  }
  async function send(key: string, submit: (text: string, handles: string[]) => Promise<unknown>) {
    const draft = read(key)
    if (draft.uploading || (!draft.text.trim() && !draft.files.length)) return
    update(key, { files: [], text: '', error: '' })
    try { await submit(draft.text.trim(), draft.files.map(file => file.handle)) }
    catch (cause) {
      const current = read(key)
      update(key, { files: [...draft.files, ...current.files], text: [draft.text, current.text].filter(Boolean).join('\n'),
        error: cause instanceof Error ? cause.message : '发送失败，请重试' })
    }
  }
  return { read, update, subscribe, send }
}
