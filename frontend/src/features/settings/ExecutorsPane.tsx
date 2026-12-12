/** SA-46 rework: Multica CollectionList + ObjectPage worker surface (not settings-modal rail). */
import { useEffect, useMemo, useRef, useState } from 'react'
import { Button, ScrollArea, Switch } from '@mantine/core'
import { ChevronRight, Plus } from 'lucide-react'
import type { ExecutorProfileDto, ExecutorProfileRequest, ExecutorProfilesDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { friendlyModelLabel } from './ExecutorAgentIcon'
import ExecutorCatalog from './ExecutorCatalogPanel'
import {
  CATALOG_LABELS, DEFAULT_CLASSES, WORKER_CLASSES, catalogEntry,
  type ExecutorCatalogEntry,
} from './executorCatalog'
import {
  WorkerCollectionRow,
  WorkerDetailIdentity,
  WorkerObjectShell,
  WorkerPropertiesPanel,
  WorkerSettingsCard,
  WorkerSettingsRow,
  WorkerVisibilityBadge,
} from './worker'

const FALLBACK_PROFILE: ExecutorProfileDto = {
  model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash', allowed_access: ['readonly'],
  max_concurrent: 1, timeout_s: 900, effort: 'low', heartbeat_interval_s: 5, enabled: true,
}
const REMOTE_LABEL = '复制远程配置说明'
const LOCAL_LABEL = '一键配置本机'
/** Multica CollectionCreateButton: icon-only Plus; accessible name (no toolbar text). */
const CATALOG_ARIA = '选择其他工具类'
const COPIED_FLASH_MS = 2400
/** Single page description — no shell+pane double stack. */
const PAGE_DESC = '从目录加入工具类后，本机一键写入 Magpie 并登记 worker；远程机器请复制配置说明。'

interface Status {
  readonly text: string
  readonly error: boolean
}

interface RemoteCopy {
  readonly prompt: string
  readonly classes: readonly string[]
  readonly expiresAt: string
}

function editable(profile: ExecutorProfileDto): ExecutorProfileRequest {
  return {
    model: profile.model, fallback_model: profile.fallback_model, allowed_access: [...profile.allowed_access],
    max_concurrent: profile.max_concurrent, timeout_s: profile.timeout_s, effort: profile.effort,
    heartbeat_interval_s: profile.heartbeat_interval_s, enabled: profile.enabled,
  }
}

export function classNames(classes: readonly string[]): string {
  return classes.map((cls) => CATALOG_LABELS[cls] ?? cls).join('、')
}

export function formatExpiry(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(date)
}

async function copyText(text: string): Promise<void> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text)
    return
  }
  if (typeof document === 'undefined') throw new Error('无法复制')
  const field = document.createElement('textarea')
  field.value = text
  field.setAttribute('readonly', '')
  field.style.position = 'fixed'
  field.style.opacity = '0'
  document.body.appendChild(field)
  field.select()
  const ok = document.execCommand?.('copy')
  document.body.removeChild(field)
  if (!ok) throw new Error('无法复制')
}

function mergeClasses(known: readonly string[] | undefined, added: readonly string[]): string[] {
  const out: string[] = []
  for (const cls of [...(known?.length ? known : DEFAULT_CLASSES), ...added]) {
    if (WORKER_CLASSES.includes(cls) && !out.includes(cls)) out.push(cls)
  }
  return out.length ? out : [...DEFAULT_CLASSES]
}

export type ExecutorsPaneProps = ScreenProps & {
  readonly transport?: KernelTransport
  /** In-shell CollectionPage host (AppRail stays visible; no fixed overlay / X). */
  readonly fullPage?: boolean
  /** Optional leave hook (rail navigation); on the in-shell full page it also backs the
   * breadcrumb root link, so the page has a visible way back to the board. Never an X control. */
  readonly onClose?: () => void
}

export default function ExecutorsPane({
  view: consoleView, transport: injected, fullPage = false, onClose,
}: ExecutorsPaneProps) {
  const fallback = useMemo(() => new KernelTransport(), [])
  const transport = injected ?? fallback
  const [refresh, setRefresh] = useState(0)
  const [profiles, setProfiles] = useState<ExecutorProfilesDto | null>(null)
  const [added, setAdded] = useState<readonly string[]>([])
  const [catalogOpen, setCatalogOpen] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState<'local' | 'remote' | 'toggle' | null>(null)
  const [remote, setRemote] = useState<RemoteCopy | null>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const [fallbackCommand, setFallbackCommand] = useState<string | null>(null)
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    setStatus(null)
    void transport.fetchExecutorProfiles()
      .then((data) => {
        if (!alive.current) return
        if (!data.profiles || !Array.isArray(data.known_classes)) throw new Error('未收到执行器档案')
        setProfiles(data)
        const known = data.known_classes ?? []
        setAdded((current) => current.filter((cls) => !known.includes(cls)))
      })
      .catch((cause: unknown) => {
        if (alive.current) setStatus({ text: `档案加载失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true })
      })
    return () => {
      alive.current = false
      if (flashTimer.current) clearTimeout(flashTimer.current)
    }
  }, [transport, refresh])

  const classes = mergeClasses(profiles?.known_classes, added)
  const view = profiles?.profiles ?? {}
  const activeClass = selected && classes.includes(selected) ? selected : null
  const profile = activeClass ? (view[activeClass] ?? FALLBACK_PROFILE) : FALLBACK_PROFILE
  const pending = busy !== null
  const detailMode = activeClass !== null

  const markCopied = (flashKey: string) => {
    setFlash(flashKey)
    if (flashTimer.current) clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => { if (alive.current) setFlash(null) }, COPIED_FLASH_MS)
  }

  const openDetail = (cls: string) => {
    setSelected(cls)
    setStatus(null)
    setFallbackCommand(null)
    setRemote(null)
  }

  const backToList = () => {
    setSelected(null)
    setStatus(null)
    setFallbackCommand(null)
    setRemote(null)
  }

  const selectClass = (cls: string) => openDetail(cls)

  const joinClass = (entry: ExecutorCatalogEntry) => {
    if (entry.group !== 'worker') return
    setAdded((current) => current.includes(entry.id) ? current : [...current, entry.id])
    openDetail(entry.id)
    setCatalogOpen(false)
    setStatus({ text: `已加入「${entry.label}」，可用下方「${LOCAL_LABEL}」写入 Magpie 并登记 worker。`, error: false })
  }

  const toggle = async () => {
    if (!activeClass) return
    setBusy('toggle')
    try {
      const saved = await transport.putExecutorProfile(activeClass, { ...editable(profile), enabled: !profile.enabled }, uid('cmd'))
      if (!alive.current) return
      setProfiles((current) => current ? { ...current, profiles: { ...current.profiles, [activeClass]: saved } } : current)
      setStatus({ text: `「${CATALOG_LABELS[activeClass] ?? activeClass}」已${saved.enabled ? '启用' : '停用'}。`, error: false })
    } catch (cause) {
      if (alive.current) setStatus({ text: `切换失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  const applyLocal = async () => {
    if (!activeClass) return
    setBusy('local')
    setFallbackCommand(null)
    setStatus({ text: '正在配置本机…', error: false })
    try {
      const result = await transport.localExecutorSetup([activeClass], uid('cmd'), true)
      if (!alive.current) return
      const label = CATALOG_LABELS[activeClass] ?? activeClass
      const modelId = result.models?.[activeClass] || profile.model
      const modelLabel = friendlyModelLabel(modelId)
      if (result.ok) {
        setStatus({ text: `已在本机接好 Magpie 并形成 worker：「${label}」（${modelLabel}）。`, error: false })
      } else {
        if (result.command) setFallbackCommand(result.command)
        setStatus({ text: `本机配置未完成：${result.error || '请查看步骤或复制命令手动执行'}`, error: true })
      }
    } catch (cause) {
      if (alive.current) setStatus({ text: `本机配置失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  const copyFallbackCommand = async () => {
    if (!fallbackCommand) return
    try {
      await copyText(fallbackCommand)
      if (!alive.current) return
      markCopied('fallback')
      setStatus({ text: '已复制本机配置命令，请粘贴到本机终端执行。', error: false })
    } catch {
      if (alive.current) setStatus({ text: '未能写入剪贴板，请手动选中命令复制。', error: true })
    }
  }

  const copyRemote = async () => {
    if (!activeClass) return
    setBusy('remote')
    setStatus({ text: '正在生成说明…', error: false })
    const names = classNames([activeClass])
    try {
      const created = await transport.createJoinCode([activeClass], '')
      const text = created.prompt
      let copied = true
      try {
        await copyText(text)
      } catch {
        copied = false
      }
      if (!alive.current) return
      setRemote({ prompt: text, classes: created.classes?.length ? created.classes : [activeClass], expiresAt: created.expires_at })
      if (copied) {
        markCopied('remote')
        setStatus({ text: `已复制「${names}」远程配置说明，请粘贴给远程机器上的助手完成配置。`, error: false })
      } else {
        setStatus({ text: '远程配置说明已生成，但未能写入剪贴板，请在下方预览中手动选中复制。', error: true })
      }
    } catch (cause) {
      if (alive.current) setStatus({ text: `复制失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  const recopyRemote = async () => {
    if (!remote) return
    try {
      await copyText(remote.prompt)
      if (!alive.current) return
      markCopied('preview')
      setStatus({ text: `已再次复制「${classNames(remote.classes)}」远程配置说明（沿用同一接入码）。`, error: false })
    } catch {
      if (alive.current) setStatus({ text: '未能写入剪贴板，请在下方预览中手动选中复制。', error: true })
    }
  }

  const expiry = remote ? formatExpiry(remote.expiresAt) : ''
  const modelLabel = friendlyModelLabel(profile.model)
  const detailLabel = activeClass ? (CATALOG_LABELS[activeClass] ?? activeClass) : 'worker'
  const isSoon = activeClass ? catalogEntry(activeClass)?.group === 'magpie-soon' : false

  const catalogTrigger = profiles && (
    <button
      type="button"
      className="worker-icon-btn"
      aria-label={CATALOG_ARIA}
      title={CATALOG_ARIA}
      onClick={() => setCatalogOpen(true)}
    >
      <Plus size={16} aria-hidden="true" />
    </button>
  )

  const list = (
    <div className="worker-collection settings-exec-layout" role="table" aria-label="工具类列表">
      <div className="worker-collection__table">
        <div className="worker-collection__header" role="row">
          <span aria-hidden="true" />
          <span className="worker-collection__cell">名称</span>
          <span className="worker-collection__cell">状态</span>
          <span className="worker-collection__cell">模型</span>
          <span aria-hidden="true" />
          <span aria-hidden="true" />
        </div>
        {classes.map((cls) => {
          const row = view[cls] ?? FALLBACK_PROFILE
          return (
            <WorkerCollectionRow
              key={cls}
              executorClass={cls}
              label={CATALOG_LABELS[cls] ?? cls}
              status={row.enabled ? '已启用' : '已停用'}
              model={friendlyModelLabel(row.model)}
              selected={cls === activeClass}
              active={cls === activeClass}
              enabled={row.enabled}
              onSelect={() => openDetail(cls)}
            />
          )
        })}
      </div>
    </div>
  )

  const visibility = isSoon
    ? <WorkerVisibilityBadge label="即将支持" locked />
    : <WorkerVisibilityBadge label="可接 worker" />

  const detail = activeClass ? (
    <WorkerObjectShell
      aria-label={detailLabel}
      leaf={detailLabel}
      onBack={backToList}
      actions={catalogTrigger}
      panel={
        <WorkerPropertiesPanel
          classLabel={detailLabel}
          modelLabel={modelLabel}
          enabled={profile.enabled}
          visibility={visibility}
        />
      }
    >
      <WorkerDetailIdentity
        executorClass={activeClass}
        title={detailLabel}
        description={profile.enabled ? `已启用 · ${modelLabel}` : `已停用 · ${modelLabel}`}
        trailing={visibility}
      />

      <WorkerSettingsCard>
        <WorkerSettingsRow label="启用" description="停用后主脑不再把新任务派给该类 worker。">
          <Switch
            aria-label={profile.enabled ? '停用' : '启用'}
            aria-checked={profile.enabled}
            checked={profile.enabled}
            disabled={pending || isSoon}
            onChange={() => void toggle()}
          />
        </WorkerSettingsRow>
        <WorkerSettingsRow label="本机配置" description="在本机写入配置并登记执行节点。">
          <Button variant="filled" disabled={pending || isSoon} loading={busy === 'local'} onClick={() => void applyLocal()}>
            {busy === 'local' ? '正在配置本机…' : LOCAL_LABEL}
          </Button>
        </WorkerSettingsRow>
        <WorkerSettingsRow label="远程配置" description="复制说明给远程机器上的助手；本机一键不走剪贴板。">
          <Button
            variant="default"
            disabled={pending || isSoon}
            loading={busy === 'remote'}
            data-copied={flash === 'remote' ? 'true' : undefined}
            onClick={() => void copyRemote()}
          >
            {flash === 'remote' ? '已复制' : REMOTE_LABEL}
          </Button>
        </WorkerSettingsRow>
      </WorkerSettingsCard>

      {status?.text ? (
        <p
          className={`worker-status-line settings-exec-layout__status${status.error ? ' is-error' : ''}`}
          role="status"
          aria-live="polite"
        >
          {status.text}
        </p>
      ) : null}

      {fallbackCommand ? (
        <div className="worker-preview-block settings-exec-fallback" aria-label="本机配置命令回落">
          <div className="worker-preview-block__head settings-exec-fallback__head">
            <span>本机一键未完成时，可复制命令到本机终端手动执行。</span>
            <Button variant="default" size="xs" data-copied={flash === 'fallback' ? 'true' : undefined} onClick={() => void copyFallbackCommand()}>
              {flash === 'fallback' ? '已复制' : '复制命令'}
            </Button>
          </div>
          <ScrollArea.Autosize mah={180} type="auto">
            <pre className="worker-preview settings-exec-remote__preview" tabIndex={0}>{fallbackCommand}</pre>
          </ScrollArea.Autosize>
        </div>
      ) : null}

      {remote ? (
        <div className="worker-preview-block settings-exec-remote" aria-label="远程配置说明预览">
          <div className="worker-preview-block__head settings-exec-remote__head">
            <span>远程配置说明</span>
            <Button variant="default" size="xs" disabled={pending} data-copied={flash === 'preview' ? 'true' : undefined} onClick={() => void recopyRemote()}>
              {flash === 'preview' ? '已复制' : '再次复制'}
            </Button>
          </div>
          <p className="settings-exec-remote__meta worker-collection__cell--muted">
            适用工具类：{classNames(remote.classes)}
            {expiry ? ` · 接入码有效期至 ${expiry}（北京时间），仅一次` : ''}
          </p>
          <ScrollArea.Autosize mah={280} type="auto">
            <pre className="worker-preview settings-exec-remote__preview" tabIndex={0} aria-label="远程配置说明全文">{remote.prompt}</pre>
          </ScrollArea.Autosize>
        </div>
      ) : null}
    </WorkerObjectShell>
  ) : null

  /* Multica CollectionPageHeader (layout/collection-page.tsx): a list page has ONE header row, so the
   * board crumb sits inside the existing .worker-page-header, ahead of the title — not in a second
   * 48px .worker-breadcrumb band above it. The leading crumb is the thing's real container and
   * clicking it navigates up; on the in-shell CollectionPage that container is the board (onClose).
   * Detail pages keep WorkerObjectShell's own breadcrumb (worker › class), whose root is this list.
   * Classes are the already-ported .worker-breadcrumb__link / __chevron (styles/worker-multica.css);
   * nothing here is a dialog X. No crumb at all without onClose (non-fullPage embed).
   * Embed also drops the `worker` h1: the settings page header (settings-page__head-title) already
   * titles the pane, so the embed's header row keeps description + catalog action only. It is not
   * rendered and then hidden with CSS — there is simply no second title node. */
  const listCrumb = fullPage && onClose ? (
    <>
      <button type="button" className="worker-breadcrumb__link" onClick={onClose}>看板</button>
      <ChevronRight className="worker-breadcrumb__chevron" aria-hidden="true" />
    </>
  ) : null
  const listTitle = fullPage ? <h1 className="worker-page-header__title">worker</h1> : null

  const workers = consoleView?.workers ?? []
  const now = Date.now()
  const online = activeWorkerCount(workers, now)
  const inner = (
    <>
      {!detailMode ? (
        <>
          <div className="pivot-nodes">
            <strong>执行节点</strong>
            <span>{consoleView?.connected ? `${online} / ${workers.length} 在线` : '连接中断'}</span>
            <p>{!consoleView?.connected ? '重新连接后会更新节点状态。' : online
              ? '节点将按能力领取匹配的任务。'
              : '目前没有可用节点。选择下方执行器，配置本机或查看远程接入说明。'}</p>
            {workers.length > 0 && <details>
              <summary>节点详情</summary>
              <ul>{workers.map((worker) => {
                const status = worker.revoked ? '已撤销' : worker.paused ? '已暂停'
                  : !consoleView.connected ? '状态未知' : activeWorkerCount([worker], now) ? '在线' : '离线'
                return <li key={worker.id}>
                  <span title={worker.id}>{worker.name || worker.id}</span>
                  <span>{status}</span>
                  <span>并发上限 {worker.capacity}</span>
                  <span>{worker.last_seen_at ? '上次心跳 ' + formatExpiry(worker.last_seen_at) : '暂无心跳'}</span>
                </li>
              })}</ul>
            </details>}
          </div>
          <header className="worker-page-header">
            {!fullPage && <strong className="pivot-executor-label">执行器配置</strong>}
            {listCrumb}
            {listTitle}
            <p className="worker-page-header__desc settings-exec-hint">{PAGE_DESC}</p>
            <div className="worker-page-header__actions">{catalogTrigger}</div>
          </header>
          <div className="worker-page-body">{profiles ? list : status?.error
            ? <p role="alert">{status.text} <button type="button" className="pivot-refresh" onClick={() => setRefresh(refresh + 1)}>重试</button></p>
            : <p role="status">正在读取执行器档案…</p>}</div>
        </>
      ) : detail}
      <ExecutorCatalog
        opened={catalogOpen}
        added={classes}
        onClose={() => setCatalogOpen(false)}
        onJoin={joinClass}
        onSelect={selectClass}
      />
    </>
  )

  // In-shell CollectionPage: fills sa41-card__page; AppRail remains visible. No fixed overlay / X.
  if (fullPage) {
    return (
      <div className="worker-surface settings-exec" data-mc="worker-page">
        {inner}
      </div>
    )
  }

  return <div className="settings-exec worker-embed" data-mc="worker-page">{inner}</div>
}
