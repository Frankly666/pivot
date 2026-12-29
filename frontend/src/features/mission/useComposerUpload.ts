import { useCallback, useRef, useState } from 'react'
import { createTransientPreview, isImageAttachment, registerLocalPreview, revokeTransientPreview, type UploadingAttachmentPreview } from '../../ui/attachmentPreview'
import { pushProgressToast, updateProgressToast } from '../../ui/CraftToast'
import { createChatDrafts } from './chatDrafts'
import type { KernelTransport } from '../../lib/transport'

type DraftStore = ReturnType<typeof createChatDrafts>
type UploadComposer = { readonly transport: KernelTransport; readonly daily?: string }

export function dailyImageFile(file: File): boolean {
  if (file.type) return file.type === 'image/png' || file.type === 'image/jpeg'
  return /\.(png|jpe?g)$/i.test(file.name)
}

export function dailyImageAttachment(file: { readonly media_type: string }): boolean {
  return file.media_type === 'image/png' || file.media_type === 'image/jpeg'
}

export function useComposerUpload({ composer, drafts, scope, disabled, inputDisabled, imagesOnly }: {
  readonly composer?: UploadComposer
  readonly drafts: DraftStore
  readonly scope: string
  readonly disabled: boolean
  readonly inputDisabled: boolean
  readonly imagesOnly: boolean
}) {
  const [dragging, setDragging] = useState(false)
  const [uploadingItems, setUploadingItems] = useState<readonly UploadingAttachmentPreview[]>([])
  const dragDepth = useRef(0)
  const upload = useCallback(async (file: File) => {
    if (!composer || disabled || inputDisabled) return
    if (drafts.read(scope).files.length >= 4) { drafts.update(scope, { error: '最多添加 4 个附件。' }); return }
    if (imagesOnly && !dailyImageFile(file)) { drafts.update(scope, { error: '云端 Daily 仅支持 PNG/JPEG 图片附件。' }); return }
    const tempId = `up-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    const isImage = isImageAttachment(file.type, file.name)
    const previewUrl = isImage ? createTransientPreview(file) : undefined
    setUploadingItems(prev => [...prev, { tempId, title: file.name, media_type: file.type, size: file.size, previewUrl, isImage }])
    drafts.update(scope, { uploading: true, error: '' })
    const toastId = pushProgressToast(`正在上传 ${file.name}`, 24)
    const tick = typeof window !== 'undefined' ? window.setTimeout(() => updateProgressToast(toastId, { progress: 74 }), 280) : undefined
    try {
      const result = await composer.transport.uploadAttachment(file, file.name, undefined, composer.daily)
      if (tick !== undefined) window.clearTimeout(tick)
      if (previewUrl || isImage) registerLocalPreview(result.handle, previewUrl ?? file)
      drafts.update(scope, { files: [...drafts.read(scope).files, result] })
      updateProgressToast(toastId, { text: `已附加 ${file.name}`, done: true, tone: 'ok' })
    } catch (cause) {
      if (tick !== undefined) window.clearTimeout(tick)
      revokeTransientPreview(previewUrl)
      const message = cause instanceof Error ? cause.message : '附件上传失败'
      drafts.update(scope, { error: message })
      updateProgressToast(toastId, { text: message, done: true, tone: 'danger' })
    } finally {
      setUploadingItems(prev => prev.filter(item => item.tempId !== tempId))
      drafts.update(scope, { uploading: false })
    }
  }, [composer, disabled, drafts, imagesOnly, inputDisabled, scope])
  const uploadFiles = useCallback((incoming: readonly File[]) => {
    const valid = incoming.filter(file => file.size > 0)
    if (!valid.length || !composer || disabled || inputDisabled) return
    const room = Math.max(0, 4 - drafts.read(scope).files.length)
    if (!room) { drafts.update(scope, { error: '最多添加 4 个附件。' }); return }
    void valid.slice(0, room).reduce((chain, file) => chain.then(() => upload(file)), Promise.resolve())
  }, [composer, disabled, drafts, inputDisabled, scope, upload])
  return { dragging, setDragging, uploadingItems, dragDepth, upload, uploadFiles }
}
