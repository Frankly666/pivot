/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-ui__CardActionBar.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:304 (data-act="settings-model")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/**
 * Generic action bar. It renders by `kind` / `tone` / `input` / `confirm` only and never
 * interprets labels or ids:
 *   - no input, no confirm  -> run immediately
 *   - confirm               -> inline second confirmation first
 *   - input                 -> inline field; always visible when `inline` is set (the card's
 *                              quick input), otherwise it opens on click
 *   - link                  -> run (the executor resolves the href and opens a new window)
 */

import './CardActionBarMobile.css'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { CardAction, CardActionContext } from '../contracts/api'
import { SendGlyph } from './primitives'

/** Tone is the only styling hook; these three class names are the contract with mission.css. */
const TONE_CLASS: Record<CardAction['tone'], string> = {
  primary: 'card-action--primary',
  default: 'card-action--default',
  danger: 'card-action--danger',
}

export interface CardActionBarProps {
  readonly actions: readonly CardAction[]
  readonly context: CardActionContext
  readonly disabled?: boolean
  readonly pending?: boolean
  readonly error?: string | null
  readonly hint?: string | null
  /** When true, an input action is rendered as an always-visible field instead of opening on click. */
  readonly inline?: boolean
  /** Inline field with a text submit button (banners) instead of the compact arrow (cards). */
  readonly labelled?: boolean
  readonly draft?: string
  readonly onDraftChange?: (text: string) => void
  readonly onRun: (action: CardAction, text?: string) => void
  readonly onCancel?: () => void
  /** Resolves a link action's href (transport owns URL building). Without it a link renders as a button and goes through onRun. */
  readonly resolveHref?: (href: string) => string
}

export function CardActionBar({ actions, context, disabled = false, pending = false, error = null, hint = null, inline = false, labelled = false, draft = '', onDraftChange, onRun, onCancel, resolveHref }: CardActionBarProps) {
  const [openId, setOpenId] = useState<string | null>(null)
  const [confirmingId, setConfirmingId] = useState<string | null>(null)
  const [text, setText] = useState('')
  const composing = useRef(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (openId) inputRef.current?.focus()
  }, [openId])

  // A new target (gate resolved elsewhere, card moved) must not keep an open field or confirmation alive.
  useEffect(() => {
    setOpenId(null)
    setConfirmingId(null)
    setText('')
  }, [context.taskId, context.gateId])

  const reset = () => {
    setOpenId(null)
    setConfirmingId(null)
    setText('')
  }
  const fire = (action: CardAction, value?: string) => {
    reset()
    onRun(action, value)
  }
  const begin = (action: CardAction) => {
    if (action.input) {
      setConfirmingId(null)
      setText('')
      setOpenId(action.id)
      return
    }
    if (action.confirm) {
      setOpenId(null)
      setConfirmingId(action.id)
      return
    }
    fire(action)
  }
  const submit = (action: CardAction, value: string) => {
    const clean = value.trim()
    if (action.input?.required && !clean) return
    fire(action, action.input ? clean : undefined)
  }
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>, action: CardAction, value: string) => {
    if (event.nativeEvent.isComposing || composing.current || event.nativeEvent.keyCode === 229) return
    if (event.key === 'Enter') {
      event.preventDefault()
      if (!event.repeat) submit(action, value)
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      reset()
      onCancel?.()
    }
  }

  const confirming = actions.find((action) => action.id === confirmingId)
  if (confirming) {
    return (
      <div data-card-actions="" className="card__decision card-action-confirm" role="group" aria-label="确认">
        <span className="card-action-confirm__text">{confirming.confirm}</span>
        <button type="button" className={`card-action ${TONE_CLASS[confirming.tone]}`} disabled={disabled || pending} onClick={() => fire(confirming)}>确认</button>
        <button type="button" className="card-action card-action--default" disabled={pending} onClick={() => { reset(); onCancel?.() }}>取消</button>
      </div>
    )
  }

  const opened = actions.find((action) => action.id === openId && action.input)
  if (opened?.input) {
    return (
      <div data-card-actions="" className="card__inline-form" role="group" aria-label={opened.label}>
        <input
          ref={inputRef}
          value={text}
          placeholder={opened.input.placeholder}
          aria-label={opened.label}
          autoComplete="off"
          disabled={disabled}
          onChange={(event) => setText(event.target.value)}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onKeyDown={(event) => onKeyDown(event, opened, text)}
        />
        {error ? <span className="card__quick-hint" role="status">{error}</span> : null}
        <button type="button" className={`card-action ${TONE_CLASS[opened.tone]}`} disabled={disabled || pending || (opened.input.required && !text.trim())} onClick={() => submit(opened, text)}>{opened.label}</button>
        <button type="button" className="card-action card-action--default" disabled={pending} onClick={() => { reset(); onCancel?.() }}>取消</button>
      </div>
    )
  }

  // A confirmed action is secondary: it sits after the immediate ones so the primary choice stays first.
  const buttons = actions.filter((action) => !action.input).sort((a, b) => Number(Boolean(a.confirm)) - Number(Boolean(b.confirm)))
  const field = inline ? actions.find((action) => action.input) : undefined
  return (
    <div data-card-actions="" className="card__decision" role="group">
      {buttons.map((action) => action.kind === 'link' && action.href && resolveHref ? (
        // A link is a real anchor: the href is resolved by transport and opens in a new window.
        <a key={action.id} className={`card-action ${TONE_CLASS[action.tone]}`} href={resolveHref(action.href)} target="_blank" rel="noopener noreferrer">{action.label}</a>
      ) : (
        <button key={action.id} type="button" className={`card-action ${TONE_CLASS[action.tone]}`} disabled={disabled || pending} onClick={() => begin(action)}>{action.label}</button>
      ))}
      {field?.input ? (
        <div className={labelled ? 'card__inline-form' : 'card__quick'}>
          <input
            className={labelled ? '' : 'card__quick-input'}
            value={draft}
            placeholder={field.input.placeholder}
            aria-label={field.label}
            autoComplete="off"
            disabled={disabled}
            onChange={(event) => onDraftChange?.(event.target.value)}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            onKeyDown={(event) => onKeyDown(event, field, draft)}
          />
          {error ? <span className="card__quick-hint" role="status">{error}</span> : null}
          {labelled ? (
            <button type="button" className={`card-action ${TONE_CLASS[field.tone]}`} disabled={disabled || pending || (field.input.required && !draft.trim())} onClick={() => submit(field, draft)}>{field.label}</button>
          ) : (
            <button type="button" className="card__quick-send" aria-label={field.label} disabled={disabled || pending || (field.input.required && !draft.trim())} onClick={() => submit(field, draft)}>
              <SendGlyph />
            </button>
          )}
        </div>
      ) : null}
      {hint ? <span className="card__decision-label">{hint}</span> : null}
    </div>
  )
}
