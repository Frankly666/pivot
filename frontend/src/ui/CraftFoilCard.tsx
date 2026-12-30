import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { isSafeImageSrc } from './attachmentPreview'
import './craft-foil-card.css'

export type CraftFoilPreset = 'etched' | 'chrome' | 'prism'

export function CraftFoilCard({
  name, badge, coverSrc, hash, publisher, version, sourceUrl, accessTier,
}: {
  name: string
  badge?: string
  coverSrc?: string | null
  hash?: string
  publisher?: string
  version?: string
  sourceUrl?: string
  accessTier?: string
}) {
  const [preset, setPreset] = useState<CraftFoilPreset>('etched')
  const [flipped, setFlipped] = useState(false)
  const cardRef = useRef<HTMLDivElement>(null)
  const rectRef = useRef<DOMRect | null>(null)
  const rafRef = useRef(0)
  const flipTimerRef = useRef<number | null>(null)
  const pendingRef = useRef<{ rx: number; ry: number; lx: number; ly: number } | null>(null)

  useEffect(() => () => {
    if (rafRef.current && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafRef.current)
    if (flipTimerRef.current !== null) window.clearTimeout(flipTimerRef.current)
  }, [])

  const flushTilt = () => {
    rafRef.current = 0
    const el = cardRef.current
    const next = pendingRef.current
    if (!el || !next) return
    el.style.setProperty('--foil-rx', `${next.rx}deg`)
    el.style.setProperty('--foil-ry', `${next.ry}deg`)
    el.style.setProperty('--foil-lx', `${next.lx}%`)
    el.style.setProperty('--foil-ly', `${next.ly}%`)
  }
  const onEnter = (event: PointerEvent<HTMLDivElement>) => {
    rectRef.current = event.currentTarget.getBoundingClientRect()
    event.currentTarget.setAttribute('data-tilting', 'true')
  }
  const tilt = (event: PointerEvent<HTMLDivElement>) => {
    if (document.documentElement.dataset.reducedMotion === 'true' || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
    const rect = rectRef.current ?? event.currentTarget.getBoundingClientRect()
    rectRef.current = rect
    const x = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * 2 - 1
    const y = ((event.clientY - rect.top) / Math.max(rect.height, 1)) * 2 - 1
    pendingRef.current = {
      rx: Math.max(-12, Math.min(12, y * -12)),
      ry: Math.max(-12, Math.min(12, x * 12)),
      lx: 50 + x * 30,
      ly: 50 + y * 30,
    }
    if (typeof requestAnimationFrame === 'function') {
      if (!rafRef.current) rafRef.current = requestAnimationFrame(flushTilt)
    } else {
      flushTilt()
    }
  }
  const reset = () => {
    if (rafRef.current && typeof cancelAnimationFrame === 'function') { cancelAnimationFrame(rafRef.current); rafRef.current = 0 }
    rectRef.current = null
    pendingRef.current = null
    if (!cardRef.current) return
    cardRef.current.removeAttribute('data-tilting')
    cardRef.current.style.setProperty('--foil-rx', '0deg')
    cardRef.current.style.setProperty('--foil-ry', '0deg')
  }
  const flip = () => {
    const el = cardRef.current
    if (el) {
      el.setAttribute('data-flipping', 'true')
      if (flipTimerRef.current !== null) window.clearTimeout(flipTimerRef.current)
      flipTimerRef.current = window.setTimeout(() => {
        flipTimerRef.current = null
        cardRef.current?.removeAttribute('data-flipping')
      }, 400)
    }
    setFlipped(value => !value)
  }
  const keyFlip = (event: KeyboardEvent<HTMLDivElement>) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); flip() } }
  const safeCover = coverSrc && isSafeImageSrc(coverSrc) ? coverSrc : undefined
  return <div ref={cardRef} className="craft-foil-card" data-preset={preset} data-flipped={flipped ? 'true' : 'false'} role="button" tabIndex={0}
    aria-label={`${name} 能力凭证`} onClick={flip} onKeyDown={keyFlip} onPointerEnter={onEnter} onPointerMove={tilt} onPointerLeave={reset}>
    <div className="craft-foil-card__inner">
      <section className="craft-foil-card__face craft-foil-card__front" aria-hidden={flipped}>
        {safeCover && <img className="craft-foil-card__cover" src={safeCover} alt="" />}
        <span className="craft-foil-card__sheen" aria-hidden="true" /><span className="craft-foil-card__rim" aria-hidden="true" />
        <div className="craft-foil-card__front-copy"><span className="craft-foil-card__badge">{badge ?? '能力凭证'}</span><strong>{name}</strong><small>点击查看签名信息</small></div>
        <div className="craft-foil-card__presets" aria-label="材质预设" onClick={event => event.stopPropagation()}>
          {(['etched', 'chrome', 'prism'] as const).map(value => <button key={value} type="button" aria-pressed={preset === value} onClick={() => setPreset(value)}>{value}</button>)}
        </div>
      </section>
      <section className="craft-foil-card__face craft-foil-card__back" aria-hidden={!flipped}>
        <span className="craft-foil-card__edge" aria-hidden="true" /><strong>{name}</strong>
        <dl><div><dt>SHA-256</dt><dd>{hash || '未提供'}</dd></div><div><dt>发布者</dt><dd>{publisher || '未声明'}</dd></div><div><dt>版本</dt><dd>{version || '未声明'}</dd></div><div><dt>来源 URL</dt><dd>{sourceUrl || '未提供'}</dd></div><div><dt>权限层级</dt><dd>{accessTier || '未声明'}</dd></div></dl>
      </section>
    </div>
  </div>
}
