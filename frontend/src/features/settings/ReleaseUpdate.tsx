import { useEffect, useId, useRef, useSyncExternalStore } from 'react'
import { resolveApiBase } from '../../lib/transport'
import { RailDownloadStatus, type CurrentUpdateRailProjection, currentRailDownload } from '../../registry/RailDownloadStatus'
import type { RefObject } from 'react'
import { isIntranetHttp } from '../../lib/cloud'
import './release-status.css'

import {
  createReleasePage, FINDING, parseReleaseView, reserveReleaseReload, updateFeedback, updateToken, updating,
  type Confirmation, type View,
} from './releaseUpdateFeedback'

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

interface Props {
  readonly upper?: RefObject<HTMLUListElement | null>
  readonly footer?: RefObject<HTMLDivElement | null>
  readonly settings?: boolean
}

export function ReleaseUpdate({ upper, footer, settings = false }: Props) {
  const snapshot = useSyncExternalStore(releasePage.subscribe, releasePage.snapshot, releasePage.initial)
  const { view, available, checking, notice } = snapshot
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const headline = useId()
  const visible = useRef(false)
  const dialogGeneration = useRef(0)
  const operation = view?.operation
  const operationId = operation?.operation_id
  const host = isIntranetHttp()

  useEffect(() => {
    if (!host) return
    let stopped = false
    let timer = 0
    async function tick() {
      await releasePage.read()
      if (!stopped) timer = window.setTimeout(tick, visible.current ? 1400 : 7000)
    }
    const resume = () => {
      releasePage.expireProof()
      if (document.visibilityState === 'visible') void releasePage.read()
    }
    document.addEventListener('visibilitychange', resume)
    void tick()
    return () => {
      stopped = true
      visible.current = false
      ++dialogGeneration.current
      releasePage.close(headline)
      document.removeEventListener('visibilitychange', resume)
      window.clearTimeout(timer)
    }
  }, [host, headline])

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

  if (!host || !view?.managed) return null
  const phase = feedback.text
  const projection: CurrentUpdateRailProjection | null = available && operation && operation.phase === 'download'
    ? { operationId: operation.operation_id, revision: operation.revision, snapshot: {
        operation_id: operation.operation_id, revision: operation.revision, phase: 'download',
        downloaded_bytes: operation.received_bytes, signed_total_bytes: operation.signed_total_bytes,
      } } : null
  const down = currentRailDownload(projection)
  if (!settings && view.state !== 'available' && view.state !== 'blocked' && !operation) return null
  const label = !available ? (checking ? '正在核对状态' : '正在重新连接')
    : phase && updating(operation?.phase) ? phase
    : view.state === 'available' ? '更新' : view.state === 'blocked' ? '暂不可更新' : '检查更新'
  return <>
    {!settings && down && upper && footer &&
      <RailDownloadStatus ratio={down.ratio} upper={upper} footer={footer} />}
    <button type="button" ref={trigger} className={'pivot-update-trigger' + (settings ? ' is-settings' : '')}
      data-download={down ? '' : undefined} title={label} aria-label={label}
      onClick={() => {
        visible.current = true
        ++dialogGeneration.current
        dialog.current?.showModal()
        if (!updating(operation?.phase) && operation?.phase !== 'uncertain') void check()
      }}>
      {!down && <span aria-hidden="true">↑ </span>}{label}
    </button>
    <dialog ref={dialog} aria-labelledby={headline} className="pivot-release__panel pivot-update-panel"
      onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation() }}
      onClose={() => {
        visible.current = false
        ++dialogGeneration.current
        releasePage.close(headline)
        trigger.current?.focus()
      }}>
      <h2 id={headline}>{view.target ? '更新到 ' + view.target.version : '服务器更新'}</h2>
      <div className="pivot-update-panel__content">
        {view.current && <p>{available ? '当前服务版本' : '上次核实版本'} {view.current.version}</p>}
        {!available && <p role="status">{checking ? '正在核对更新状态。'
          : '正在重新连接同一工作台。此时不判断更新是否完成。'}</p>}
        {phase && <p role="status">{phase}{down?.ratio != null ? ' · ' + Math.floor(down.ratio * 100) + '%' : ''}</p>}
        {notice && <p role="status">{notice}</p>}
        {view.state === 'blocked' && <section className="pivot-update-warning" role="status">
          <strong>此版本不能直接更新</strong>
          <ul>{(Array.isArray(view.findings) ? view.findings : []).slice(0, 20).map((item, i) =>
            <li key={i}>{item.plugin ? item.plugin + '：' : ''}{FINDING[item.code] ?? '有尚未验证的兼容项。'}</li>)}</ul>
        </section>}
        {view.notes && GROUPS.map(([key, title]) => {
          const rows = view.notes?.[key]
          if (!Array.isArray(rows) || !rows.length) return null
          return <section key={key}><h3>{title}</h3><ul>{rows.slice(0, 12).map((line, i) =>
            typeof line === 'string' && <li key={i}>{line.slice(0, 320)}</li>)}</ul></section>
        })}
      </div>
      <footer>
        <button type="button" onClick={() => dialog.current?.close()}>稍后</button>
        {!updating(operation?.phase) && operation?.phase !== 'uncertain' && !canConfirm && view.state !== 'blocked' &&
          <button type="button" disabled={checking} onClick={() => void check()}>重新检查</button>}
        {operation && ['submitting', 'download', 'verify'].includes(operation.phase) &&
          <button type="button" disabled={!available || checking} onClick={() => void onCancel()}>取消更新</button>}
        {(canConfirm || view.state === 'blocked') && <button type="button"
          className={view.state === 'blocked' ? 'pivot-update-blocked' : 'pivot-update-primary'}
          disabled={!canConfirm} onClick={() => void onConfirm()}>
          {view.state === 'blocked' ? '不能更新' : '更新并重启'}
        </button>}
      </footer>
    </dialog>
  </>
}
