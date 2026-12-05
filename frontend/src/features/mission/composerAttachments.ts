/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__composerAttachments.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:316 (data-act="settings-nav")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { AttachmentDto } from '../../contracts/api'

export interface ComposerAttachment {
  readonly key: string
  readonly file: File
  readonly state: 'uploading' | 'ready' | 'failed'
  readonly uploaded?: AttachmentDto
  readonly error?: string
}

export const MAX_COMPOSER_ATTACHMENTS = 4
export const MAX_COMPOSER_BYTES = 8 * 1024 * 1024
export const MAX_COMPOSER_TEXT_BYTES = 64 * 1024

export function validateFile(file: File): string | null {
  const supported = ['image/png', 'image/jpeg', 'text/plain', 'text/markdown'].includes(file.type) || /\.(txt|md|markdown)$/i.test(file.name)
  if (!supported) return '仅支持 PNG、JPEG、TXT 或 Markdown。'
  if (file.size === 0 || file.size > MAX_COMPOSER_BYTES) return '附件为空或超过 8 MiB。'
  if (!file.type.startsWith('image/') && file.size > MAX_COMPOSER_TEXT_BYTES) return '单份文本不得超过 64 KiB。'
  return null
}

export function attachmentSize(n: number): string {
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`
}

export function attachmentKey(file: File): string {
  return `${file.name}:${file.size}:${file.lastModified}:${globalThis.crypto?.randomUUID?.() ?? Math.random()}`
}

export function removeAttachment(items: readonly ComposerAttachment[], key: string): readonly ComposerAttachment[] {
  return items.filter((item) => item.key !== key)
}
