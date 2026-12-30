import type { AttachmentDto, MessageDto } from '../contracts/api'
import { resolveApiBase } from '../lib/transport'

export interface ChatAttachmentItem {
  readonly handle: string
  readonly title: string
  readonly media_type: string
  readonly size?: number
  readonly url: string
  readonly isImage: boolean
}

export interface UploadingAttachmentPreview {
  readonly tempId: string
  readonly title: string
  readonly media_type: string
  readonly size: number
  readonly previewUrl?: string
  readonly isImage: boolean
}

const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif|avif|bmp)$/i
const SAFE_DATA_IMAGE_RE = /^data:image\/(?:png|jpeg|jpg|gif|webp|avif|bmp);base64,[a-z0-9+/=\s]+$/i
const MAX_LOCAL_PREVIEWS = 48

const localPreviews = new Map<string, string>()

function revokeIfBlob(url?: string): void {
  if (!url || !url.startsWith('blob:')) return
  if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
    try {
      URL.revokeObjectURL(url)
    } catch {
      // Ignore revoke failures in synthetic environments.
    }
  }
}

export function isImageAttachment(mediaType?: string, title?: string): boolean {
  if (typeof mediaType === 'string' && /^image\//i.test(mediaType.trim())) return true
  if (typeof title === 'string' && IMAGE_EXT_RE.test(title.trim())) return true
  return false
}

export function createTransientPreview(file: Blob): string | undefined {
  if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') return undefined
  try {
    return URL.createObjectURL(file)
  } catch {
    return undefined
  }
}

export function revokeTransientPreview(url?: string): void {
  if (!url || !url.startsWith('blob:')) return
  for (const retained of localPreviews.values()) {
    if (retained === url) return
  }
  revokeIfBlob(url)
}

export function registerLocalPreview(handle: string, source: Blob | string): string | undefined {
  const url = typeof source === 'string' ? source : createTransientPreview(source)
  if (!url) return undefined
  const previous = localPreviews.get(handle)
  if (previous && previous !== url) {
    localPreviews.delete(handle)
    revokeTransientPreview(previous)
  } else if (previous === url) {
    localPreviews.delete(handle)
  }
  localPreviews.set(handle, url)
  while (localPreviews.size > MAX_LOCAL_PREVIEWS) {
    const oldest = localPreviews.entries().next().value
    if (!oldest) break
    localPreviews.delete(oldest[0])
    revokeTransientPreview(oldest[1])
  }
  return url
}

export function getLocalPreview(handle: string): string | undefined {
  return localPreviews.get(handle)
}

export function attachmentPreviewUrl(handle: string, dailyThreadId?: string): string {
  const cached = localPreviews.get(handle)
  if (cached) return cached
  const query = dailyThreadId ? `?thread=${encodeURIComponent(dailyThreadId)}` : ''
  return `${resolveApiBase()}/user/attachments/${encodeURIComponent(handle)}${query}`
}

export function toChatAttachment(file: AttachmentDto, dailyThreadId?: string): ChatAttachmentItem {
  const isImage = isImageAttachment(file.media_type, file.title)
  return {
    handle: file.handle,
    title: file.title,
    media_type: file.media_type,
    size: file.size,
    url: attachmentPreviewUrl(file.handle, dailyThreadId),
    isImage,
  }
}

export function extractAttachments(message: MessageDto, dailyThreadId?: string): readonly ChatAttachmentItem[] {
  if (message.role !== 'user') return []
  const out: ChatAttachmentItem[] = []
  for (const block of message.blocks ?? []) {
    if (block.kind !== 'attachments' || !Array.isArray(block.items)) continue
    for (const raw of block.items) {
      if (!raw || typeof raw !== 'object') continue
      const handle = typeof raw.handle === 'string' ? raw.handle : ''
      const title = typeof raw.title === 'string' ? raw.title : handle || '附件'
      const mediaType = typeof raw.media_type === 'string' ? raw.media_type : ''
      const size = typeof raw.size === 'number' && Number.isFinite(raw.size) ? raw.size : undefined
      if (!handle) continue
      out.push({
        handle,
        title,
        media_type: mediaType,
        size,
        url: attachmentPreviewUrl(handle, dailyThreadId),
        isImage: isImageAttachment(mediaType, title),
      })
    }
  }
  return out
}

export function formatFileSize(bytes?: number): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${Math.round(bytes)} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10_240 ? 1 : 0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function isSafeImageSrc(src?: string): boolean {
  if (!src) return false
  const value = src.trim()
  if (!value) return false
  if (value.startsWith('//')) return false
  if (value.startsWith('/')) return true
  if (value.startsWith('blob:')) return true
  if (/^https?:\/\//i.test(value)) return true
  return SAFE_DATA_IMAGE_RE.test(value)
}
