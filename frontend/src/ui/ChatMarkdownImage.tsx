import { useState } from 'react'
import { ImageOff, ZoomIn } from 'lucide-react'
import { isSafeImageSrc } from './attachmentPreview'
import { ImageLightbox } from './ImageLightbox'
import './chatMedia.css'

export function ChatMarkdownImage({ src, alt }: { readonly src?: string; readonly alt?: string }) {
  const [open, setOpen] = useState(false)
  const [failed, setFailed] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const safe = isSafeImageSrc(src)
  const title = (alt ?? '').trim() || '图片'

  if (!safe || !src || failed) {
    return (
      <span className="p2-md-img-fallback" role="img" aria-label={title}>
        <ImageOff size={15} aria-hidden />
        <span>{title}</span>
      </span>
    )
  }

  return (
    <>
      <span className="p2-md-img-wrap">
        <button
          type="button"
          className={`p2-md-img-btn${loaded ? ' is-loaded' : ''}`}
          aria-label={`放大查看 ${title}`}
          onClick={() => setOpen(true)}
        >
          <img
            src={src}
            alt={title}
            loading="lazy"
            className="p2-md-img"
            onLoad={() => setLoaded(true)}
            onError={() => setFailed(true)}
          />
          <span className="p2-msg-gallery__zoom" aria-hidden>
            <ZoomIn size={13} strokeWidth={1.9} />
          </span>
        </button>
        {alt?.trim() && <span className="p2-md-img-caption">{alt.trim()}</span>}
      </span>
      <ImageLightbox
        open={open}
        images={[{ src, title }]}
        onClose={() => setOpen(false)}
      />
    </>
  )
}
