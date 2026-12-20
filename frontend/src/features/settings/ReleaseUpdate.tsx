import { useEffect, useId, useRef, useSyncExternalStore } from 'react'
import { AlertCircle, CheckCircle2, Loader2 } from 'lucide-react'
import { Upgrade } from '../../ui/RailIcons'
import { resolveApiBase } from '../../lib/transport'
import { RailDownloadStatus, type CurrentUpdateRailProjection, currentRailDownload } from '../../registry/RailDownloadStatus'
import { isIntranetHttp } from '../../lib/cloud'
import './release-status.css'

import {
  createReleasePage, FINDING, parseReleaseView, railUpdateEntry, reserveReleaseReload, updateFeedback, updateToken, updating,
  type Confirmation, type View,
} from './releaseUpdateFeedback'
import { createReleaseScheduler } from './releasePage'

const GROUPS = [['features', '新功能'], ['improvements', '改进'], ['fixes', '修复']] as const
const uiBuild: unknown = import.meta.env?.VITE_PIVOT_BUILD_ID

async function rpc(action?: 'check' | 'confirm' | 'cancel', args?: object, signal?: AbortSignal) {
  const path = action ? '/user/cloud/release/' + action : '/user/release-status'
  const url = new URL(resolveApiBase() + path, window.location.href)
  if (url.origin !== window.location.origin) throw new Error('origin')
  const response = await fetch(url, { method: action ? 'POST' : 'GET', signal, cache: 'no-store',
    mode: 'same-origin', credentials: 'same-origin',
    headers: action ? { 'Content-Type': 'application/json', 'X-Pivot-Intent': 'cloud' } : undefined,
    body: action ? JSON.stringify(args ?? {}) : undefined })
  if (!response.ok) throw new Error('release status unavailable')
  const view = parseReleaseView(await response.json())
  if (!view) throw new Error('release status invalid or unmanaged')
  return view
}

const releasePage = createReleasePage(signal => rpc(undefined, undefined, signal))
const releaseScheduler = createReleaseScheduler(releasePage)

interface Props {
  readonly settings?: boolean
}

export function ReleaseUpdate({ settings = false }: Props) {
  const snapshot = useSyncExternalStore(releasePage.subscribe, releasePage.snapshot, releasePage.initial)
  const { view, available, checking, notice } = snapshot
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const triggerFocused = useRef(false)
  const headline = useId()
  const visible = useRef(false)
  const dialogGeneration = useRef(0)
  const operation = view?.operation
  const operationId = operation?.operation_id
  const host = isIntranetHttp()

  useEffect(() => {
    if (!host) return
    const stop = releaseScheduler.start()
    return () => {
      releaseScheduler.setDialog(headline, false)
      stop()
      visible.current = false
      ++dialogGeneration.current
      releasePage.close(headline)
    }
  }, [host, headline])

  const railEntry = settings ? null : railUpdateEntry(snapshot)
  const railReady = !settings
  const projection: CurrentUpdateRailProjection | null = available && operation && operation.phase === 'download'
    ? { operationId: operation.operation_id, revision: operation.revision, snapshot: {
        operation_id: operation.operation_id, revision: operation.revision, phase: 'download',
        downloaded_bytes: operation.received_bytes, signed_total_bytes: operation.signed_total_bytes,
      } } : null
  const down = currentRailDownload(projection)
  const showDownload = railReady && !!down
  const showRailIcon = railReady && !!railEntry && !down

  useEffect(() => {
    const focused = triggerFocused.current
    triggerFocused.current = false
    if (settings || showRailIcon || !focused) return
    document.querySelector<HTMLElement>('.mc-rail [data-rail-settings]')?.focus({ preventScroll: true })
  }, [settings, showRailIcon])

  const feedback = updateFeedback(operation, available, view?.current?.build_id, uiBuild,
    typeof document === 'undefined' ? undefined : document.documentElement.dataset.pivotBuild)
  useEffect(() => {
    if (!feedback.reload || !operationId) return
    try {
      if (reserveReleaseReload(window.sessionStorage, operationId)) window.location.reload()
    } catch {
      // Storage was unavailable. The status already recommends a manual same-page refresh.
    }
  }, [feedback.reload, operationId])

  function action(kind: 'check' | 'confirm' | 'cancel', args: object, failure: string,
                  confirmationFrom?: (next: View) => Confirmation | undefined, expectedConfirmation?: string) {
    return releasePage.action(signal => rpc(kind, args, signal), failure, headline, confirmationFrom, expectedConfirmation)
  }

  function check() {
    const opening = dialogGeneration.current
    return action('check', {}, '暂时无法核对更新，请稍后重试。', next => {
      if (visible.current && opening === dialogGeneration.current && next.state === 'available'
          && updateToken(next.confirmation) && next.operation?.phase !== 'uncertain'
          && next.target && next.valid_until && Date.parse(next.valid_until) > Date.now()) {
        return { nonce: next.confirmation, build: next.target.build_id, until: next.valid_until }
      }
    })
  }

  const canConfirm = available && !checking && snapshot.confirmationOwner === headline
    && snapshot.confirmation && Date.parse(snapshot.confirmation.until) > Date.now()
  const onConfirm = () => {
    const confirmation = releasePage.confirmation(headline)
    if (!confirmation) { void releasePage.read(); return }
    return action('confirm', { confirmation: confirmation.nonce },
      '暂不能确认更新请求是否已生效。正在读取真实更新状态，请不要重复提交。', undefined, confirmation.nonce)
  }
  const onCancel = () => {
    releasePage.expireProof()
    const current = releasePage.snapshot()
    const op = current.view?.operation
    if (!op || current.checking || !current.available || !['submitting', 'download', 'verify'].includes(op.phase)) return
    return action('cancel', { operation_id: op.operation_id }, '暂不能确认已取消，正在读取当前更新状态。')
  }

  function open() {
    visible.current = true
    ++dialogGeneration.current
    releaseScheduler.setDialog(headline, true)
    dialog.current?.showModal()
    triggerFocused.current = false
    if (!updating(operation?.phase) && operation?.phase !== 'uncertain') void check()
  }

  if (!host || !view?.managed) return null
  const phase = feedback.text
  const label = !available ? (checking ? '正在核对状态' : '正在重新连接')
    : phase && updating(operation?.phase) ? phase
    : view.state === 'available' ? '更新' : view.state === 'blocked' ? '暂不可更新' : '检查更新'
  const busy = checking || updating(operation?.phase)
  const ratio = down?.ratio ?? null
  const percent = ratio === null ? null : Math.floor(ratio * 100)
  return <>
    {showDownload && down &&
      <RailDownloadStatus ratio={down.ratio} />}
    {showRailIcon && railEntry &&
      <button type="button" ref={trigger} className="mc-rail__icon" data-rail-update
        title={railEntry.label} aria-label={railEntry.label}
        onFocus={() => { triggerFocused.current = true }}
        onBlur={() => { triggerFocused.current = false }}
        onClick={open}>
        <Upgrade aria-hidden size={18} />
      </button>}
    {settings &&
      <button type="button" ref={trigger} className="pivot-update-trigger is-settings"
        title={label} aria-label={label} aria-busy={busy || undefined} onClick={open}>
        {!down && (busy
          ? <Loader2 size={16} aria-hidden className="animate-spin" />
          : <Upgrade size={16} aria-hidden />)}{label}
      </button>}
    <dialog ref={dialog} aria-labelledby={headline} className="pivot-release__panel pivot-update-panel p2-update-panel"
      aria-busy={busy || undefined}
      onClose={() => {
        visible.current = false
        ++dialogGeneration.current
        releaseScheduler.setDialog(headline, false)
        releasePage.close(headline)
        const fallback = document.querySelector<HTMLElement>('.mc-rail [data-rail-settings]')
        ;(trigger.current ?? fallback)?.focus({ preventScroll: true })
      }}>
      <header className="p2-update-panel__head">
        <span className="p2-update-panel__mark" aria-hidden="true"><Upgrade size={18} /></span>
        <div className="p2-update-panel__titles">
          <h2 id={headline}>{view.target ? '更新到 ' + view.target.version : '服务器更新'}</h2>
          {view.current && <p>{available ? '当前服务版本' : '上次核实版本'} {view.current.version}</p>}
        </div>
      </header>
      <div className="pivot-update-panel__content p2-update-panel__content">
        {!available && <p className="p2-update-panel__status" role="status">
          {checking ? <Loader2 size={16} aria-hidden className="animate-spin" /> : <AlertCircle size={16} aria-hidden />}
          <span>{checking ? '正在核对更新状态。' : '正在重新连接同一工作台。此时不判断更新是否完成。'}</span>
        </p>}
        {phase && <p className="p2-update-panel__status" role="status">
          {updating(operation?.phase)
            ? <Loader2 size={16} aria-hidden className="animate-spin" />
            : operation?.phase === 'installed' ? <CheckCircle2 size={16} aria-hidden /> : <AlertCircle size={16} aria-hidden />}
          <span>{phase}{percent !== null ? ' · ' + percent + '%' : ''}</span>
        </p>}
        {ratio !== null && (
          <div className="p2-update-panel__progress" role="progressbar" aria-label="更新下载进度"
            aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent ?? undefined}>
            <span style={{ width: `${Math.max(0, Math.min(100, percent ?? 0))}%` }} />
          </div>
        )}
        {notice && <p className="p2-update-panel__notice" role="alert">
          <AlertCircle size={16} aria-hidden="true" /><span>{notice}</span>
        </p>}
        {view.state === 'blocked' && <section className="pivot-update-warning p2-update-panel__warning" role="status">
          <strong>此版本不能直接更新</strong>
          <ul>{(Array.isArray(view.findings) ? view.findings : []).slice(0, 20).map((item, i) =>
            <li key={i}>{item.plugin ? item.plugin + '：' : ''}{FINDING[item.code] ?? '有尚未验证的兼容项。'}</li>)}</ul>
        </section>}
        {view.notes && GROUPS.map(([key, title]) => {
          const rows = view.notes?.[key]
          if (!Array.isArray(rows) || !rows.length) return null
          return <section className="p2-update-panel__notes" key={key}><h3>{title}</h3><ul>{rows.slice(0, 12).map((line, i) =>
            typeof line === 'string' && <li key={i}>{line.slice(0, 320)}</li>)}</ul></section>
        })}
      </div>
      <footer className="p2-update-panel__foot">
        <button type="button" onClick={() => dialog.current?.close()}>稍后</button>
        {!updating(operation?.phase) && operation?.phase !== 'uncertain' && !canConfirm && view.state !== 'blocked' &&
          <button type="button" disabled={checking} aria-busy={checking} onClick={() => void check()}>重新检查</button>}
        {operation && ['submitting', 'download', 'verify'].includes(operation.phase) &&
          <button type="button" disabled={!available || checking} onClick={() => void onCancel()}>取消更新</button>}
        {(canConfirm || view.state === 'blocked') && <button type="button"
          className={view.state === 'blocked' ? 'pivot-update-blocked' : 'pivot-update-primary'}
          disabled={!canConfirm} title={!canConfirm ? '请等待核对完成并确认版本' : undefined}
          onClick={() => void onConfirm()}>
          {view.state === 'blocked' ? '不能更新' : '更新并重启'}
        </button>}
      </footer>
    </dialog>
  </>
}
