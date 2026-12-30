import { useMemo, useState } from 'react'
import { FileText, ImageOff, X, ZoomIn } from 'lucide-react'
import type { AttachmentDto } from '../contracts/api'
import {
  formatFileSize,
  toChatAttachment,
  type ChatAttachmentItem,
  type UploadingAttachmentPreview,
} from './attachmentPreview'
import { ImageLightbox, type LightboxImage } from './ImageLightbox'
import './chatMedia.css'

function fileExtensionLabel(title: string, mediaType?: string): string {
  const match = /\.([a-z0-9]{1,6})$/i.exec(title.trim())
  if (match) return match[1]!.toUpperCase()
  if (mediaType && mediaType.includes('/')) return mediaType.split('/')[1]!.toUpperCase().slice(0, 6)
  return 'FILE'
}

export function ComposerAttachmentTray({
  files,
  uploadingItems = [],
  dailyThreadId,
  onRemove,
}: {
  readonly files: readonly AttachmentDto[]
  readonly uploadingItems?: readonly UploadingAttachmentPreview[]
  readonly dailyThreadId?: string
  readonly onRemove: (handle: string) => void
}) {
  const [lightboxIndex, setLightboxIndex] = useState<number | null>(null)
  const items = useMemo(
    () => files.map(file => toChatAttachment(file, dailyThreadId)),
    [files, dailyThreadId],
  )
  const imageItems = useMemo(() => items.filter(item => item.isImage), [items])
  const lightboxImages = useMemo<readonly LightboxImage[]>(
    () => imageItems.map(item => ({
      src: item.url,
      title: item.title,
      subtitle: formatFileSize(item.size) || undefined,
    })),
    [imageItems],
  )
  const imageIndexByHandle = useMemo(() => {
    const map = new Map<string, number>()
    imageItems.forEach((item, idx) => map.set(item.handle, idx))
    return map
  }, [imageItems])

  if (!items.length && !uploadingItems.length) return null

  return (
    <>
      <div className="orca-files p2-composer-media" role="group" aria-label="已添加附件">
        {items.map(item => {
          const sizeLabel = formatFileSize(item.size)
          if (item.isImage) {
            const imgIdx = imageIndexByHandle.get(item.handle) ?? 0
            return (
              <div key={item.handle} className="p2-media-tile" data-attachment-kind="image">
                <button
                  type="button"
                  className="p2-media-tile__thumb"
                  title={sizeLabel ? `${item.title} · ${sizeLabel}（点击放大）` : `${item.title}（点击放大）`}
                  aria-label={`预览 ${item.title}`}
                  onClick={() => setLightboxIndex(imgIdx)}
                >
                  <img src={item.url} alt={item.title} className="p2-media-tile__img" />
                  <span className="p2-media-tile__caption" aria-hidden>{item.title}</span>
                </button>
                <button
                  type="button"
                  className="p2-media-tile__remove"
                  aria-label={`移除 ${item.title}`}
                  title={`移除 ${item.title}`}
                  onClick={() => onRemove(item.handle)}
                >
                  <X size={11} strokeWidth={2.2} aria-hidden />
                </button>
              </div>
            )
          }
          return (
            <div key={item.handle} className="p2-file-chip" data-attachment-kind="file" title={item.title}>
              <span className="p2-file-chip__icon" aria-hidden>
                <FileText size={16} strokeWidth={1.7} />
              </span>
              <span className="p2-file-chip__meta">
                <span className="p2-file-chip__name">{item.title}</span>
                <span className="p2-file-chip__sub">
                  {fileExtensionLabel(item.title, item.media_type)}
                  {sizeLabel ? ` · ${sizeLabel}` : ''}
                </span>
              </span>
              <button
                type="button"
                className="p2-file-chip__remove"
                aria-label={`移除 ${item.title}`}
                title={`移除 ${item.title}`}
                onClick={() => onRemove(item.handle)}
              >
                <X size={11} strokeWidth={2.2} aria-hidden />
              </button>
            </div>
          )
        })}

        {uploadingItems.map(item => (
          item.isImage ? (
            <div
              key={item.tempId}
              className="p2-media-tile is-uploading"
              role="status"
              aria-label={`正在上传 ${item.title}`}
              data-uploading-attachment="image"
            >
              <div className="p2-media-tile__thumb">
                {item.previewUrl ? (
                  <img src={item.previewUrl} alt={item.title} className="p2-media-tile__img" />
                ) : (
                  <span className="p2-media-tile__placeholder" aria-hidden />
                )}
                <span className="p2-media-tile__spinner-wrap" aria-hidden>
                  <span className="p2-media-tile__spinner" />
                </span>
              </div>
            </div>
          ) : (
            <div
              key={item.tempId}
              className="p2-file-chip is-uploading"
              role="status"
              aria-label={`正在上传 ${item.title}`}
              data-uploading-attachment="file"
            >
              <span className="p2-file-chip__icon" aria-hidden>
                <span className="p2-media-tile__spinner p2-media-tile__spinner--sm" />
              </span>
              <span className="p2-file-chip__meta">
                <span className="p2-file-chip__name">{item.title}</span>
                <span className="p2-file-chip__sub">上传中…</span>
              </span>
            </div>
          )
        ))}
      </div>

      <ImageLightbox
        open={lightboxIndex !== null}
        images={lightboxImages}
        initialIndex={lightboxIndex ?? 0}
        onClose={() => setLightboxIndex(null)}
      />
    </>
  )
}

export function MessageAttachmentGallery({
  items,
  compact = false,
  onRemove,
}: {
  readonly items: readonly ChatAttachmentItem[]
  readonly compact?: boolean
  readonly onRemove?: (handle: string) => void
}) {
  const [lightboxIndex, setLightboxIndex] = useState<number | null>(null)
  const [brokenHandles, setBrokenHandles] = useState<ReadonlySet<string>>(() => new Set())
  const imageItems = useMemo(() => items.filter(item => item.isImage), [items])
  const docItems = useMemo(() => items.filter(item => !item.isImage), [items])
  const lightboxImages = useMemo<readonly LightboxImage[]>(
    () => imageItems.map(item => ({
      src: item.url,
      title: item.title,
      subtitle: formatFileSize(item.size) || undefined,
    })),
    [imageItems],
  )

  if (!items.length) return null

  const gridCount = Math.min(imageItems.length, 4)

  return (
    <>
      <div className={`p2-msg-media${compact ? ' is-compact' : ''}`} data-msg-media="">
        {imageItems.length > 0 && (
          <div className="p2-msg-gallery" data-count={gridCount}>
            {imageItems.map((item, idx) => {
              const broken = brokenHandles.has(item.handle)
              return (
                <div key={item.handle} className="p2-msg-gallery__item">
                  <button
                    type="button"
                    className="p2-msg-gallery__btn"
                    title={item.title}
                    aria-label={`放大查看 ${item.title}`}
                    disabled={broken}
                    onClick={() => setLightboxIndex(idx)}
                  >
                    {broken ? (
                      <span className="p2-media-broken">
                        <ImageOff size={18} aria-hidden />
                        <span>{item.title}</span>
                      </span>
                    ) : (
                      <>
                        <img
                          src={item.url}
                          alt={item.title}
                          loading="lazy"
                          className="p2-msg-gallery__img"
                          onError={() => setBrokenHandles(prev => new Set(prev).add(item.handle))}
                        />
                        {!compact && (
                          <span className="p2-msg-gallery__zoom" aria-hidden>
                            <ZoomIn size={13} strokeWidth={1.9} />
                          </span>
                        )}
                      </>
                    )}
                  </button>
                  {onRemove && (
                    <button
                      type="button"
                      className="p2-media-tile__remove"
                      aria-label={`移除 ${item.title}`}
                      onClick={() => onRemove(item.handle)}
                    >
                      <X size={11} strokeWidth={2.2} aria-hidden />
                    </button>
                  )}
                </div>
              )
            })}
          </div>
        )}

        {docItems.length > 0 && (
          <div className="p2-msg-docs">
            {docItems.map(item => (
              <div key={item.handle} className="p2-msg-doc" title={item.title}>
                <FileText size={13} strokeWidth={1.7} aria-hidden />
                <span className="p2-msg-doc__name">{item.title}</span>
                {item.size != null && <span className="p2-msg-doc__size">{formatFileSize(item.size)}</span>}
                {onRemove && (
                  <button
                    type="button"
                    className="p2-msg-doc__remove"
                    aria-label={`移除 ${item.title}`}
                    onClick={() => onRemove(item.handle)}
                  >
                    <X size={11} strokeWidth={2} aria-hidden />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <ImageLightbox
        open={lightboxIndex !== null}
        images={lightboxImages}
        initialIndex={lightboxIndex ?? 0}
        onClose={() => setLightboxIndex(null)}
      />
    </>
  )
}
