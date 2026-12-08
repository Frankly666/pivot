/** 设置「worker」：Multica agents/runtimes chrome；本机真一键写 Magpie，远程单独复制说明；目录可加入其他工具类。 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, ScrollArea, Switch } from '@mantine/core'
import type { ExecutorProfileDto, ExecutorProfileRequest, ExecutorProfilesDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { friendlyModelLabel } from './ExecutorAgentIcon'
import ExecutorCatalog from './ExecutorCatalog'
import {
  CATALOG_LABELS, DEFAULT_CLASSES, WORKER_CLASSES, catalogEntry,
  type ExecutorCatalogEntry,
} from './executorCatalog'
import { WorkerDetailIdentity, WorkerRailRow, WorkerSettingsCard } from './worker'

const FALLBACK_PROFILE: ExecutorProfileDto = {
  model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash', allowed_access: ['readonly'],
  max_concurrent: 1, timeout_s: 900, effort: 'low', heartbeat_interval_s: 5, enabled: true,
}
const REMOTE_LABEL = '复制远程配置说明'
const LOCAL_LABEL = '一键配置本机'
const CATALOG_LABEL = '+ 选择其他工具类'
const COPIED_FLASH_MS = 2400
const HINT = '选择要接入的工具类，也可从目录加入更多工具类。本机一键会写入 Magpie 并登记 worker；远程机器请复制配置说明，交给那边的助手完成。同一工具类下可有多台 worker，此处按类配置。'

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

/** Merge API known_classes and user-added ids; only worker-capable classes ever reach the rail. */
function mergeClasses(known: readonly string[] | undefined, added: readonly string[]): string[] {
  const out: string[] = []
  for (const cls of [...(known?.length ? known : DEFAULT_CLASSES), ...added]) {
    if (WORKER_CLASSES.includes(cls) && !out.includes(cls)) out.push(cls)
  }
  return out.length ? out : [...DEFAULT_CLASSES]
}

export default function ExecutorsPane({ transport: injected }: ScreenProps & { readonly transport?: KernelTransport }) {
  const fallback = useMemo(() => new KernelTransport(), [])
  const transport = injected ?? fallback
  const [profiles, setProfiles] = useState<ExecutorProfilesDto | null>(null)
  const [added, setAdded] = useState<readonly string[]>([])
  const [catalogOpen, setCatalogOpen] = useState(false)
  const [selected, setSelected] = useState<string>(DEFAULT_CLASSES[0])
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState<'local' | 'remote' | 'toggle' | null>(null)
  const [remote, setRemote] = useState<RemoteCopy | null>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const [fallbackCommand, setFallbackCommand] = useState<string | null>(null)
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    void transport.fetchExecutorProfiles()
      .then((data) => {
        if (!alive.current) return
        setProfiles(data)
        const known = data.known_classes ?? []
        setAdded((current) => current.filter((cls) => !known.includes(cls)))
        const classes = mergeClasses(known, [])
        setSelected((current) => (classes.includes(current) ? current : classes[0] ?? DEFAULT_CLASSES[0]))
      })
      .catch((cause: unknown) => {
        if (alive.current) setStatus({ text: `档案加载失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true })
      })
    return () => {
      alive.current = false
      if (flashTimer.current) clearTimeout(flashTimer.current)
    }
  }, [transport])

  const classes = mergeClasses(profiles?.known_classes, added)
  const view = profiles?.profiles ?? {}
  const activeClass = classes.includes(selected) ? selected : (classes[0] ?? DEFAULT_CLASSES[0])
  const profile = view[activeClass] ?? FALLBACK_PROFILE
  const pending = busy !== null

  const markCopied = (flashKey: string) => {
    setFlash(flashKey)
    if (flashTimer.current) clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => { if (alive.current) setFlash(null) }, COPIED_FLASH_MS)
  }

  const selectClass = (cls: string) => {
    setSelected(cls)
    setStatus(null)
    setFallbackCommand(null)
  }

  const joinClass = (entry: ExecutorCatalogEntry) => {
    if (entry.group !== 'worker') return
    setAdded((current) => current.includes(entry.id) ? current : [...current, entry.id])
    selectClass(entry.id)
    setCatalogOpen(false)
    setStatus({ text: `已加入「${entry.label}」，可用下方「${LOCAL_LABEL}」写入 Magpie 并登记 worker。`, error: false })
  }

  const toggle = async () => {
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
  const detailLabel = CATALOG_LABELS[activeClass] ?? activeClass
  const isSoon = catalogEntry(activeClass)?.group === 'magpie-soon'

  return (
    <div className="worker-pane settings-exec">
      <p className="worker-pane__hint settings-exec-hint">{HINT}</p>
      <div className="worker-pane__layout settings-exec-layout">
        <div className="worker-rail settings-exec-layout__rail" role="listbox" aria-label="工具类列表">
          <ScrollArea.Autosize mah={320} type="auto" className="worker-rail__scroll settings-exec-layout__rail-scroll">
            {classes.map((cls) => {
              const row = view[cls] ?? FALLBACK_PROFILE
              const selectedRow = cls === activeClass
              return (
                <WorkerRailRow
                  key={cls}
                  executorClass={cls}
                  label={CATALOG_LABELS[cls] ?? cls}
                  meta={row.enabled ? '已启用' : '已停用'}
                  selected={selectedRow}
                  enabled={row.enabled}
                  onSelect={() => selectClass(cls)}
                />
              )
            })}
          </ScrollArea.Autosize>
          <Button variant="light" className="worker-rail__catalog settings-exec-layout__catalog" onClick={() => setCatalogOpen(true)}>
            {CATALOG_LABEL}
          </Button>
        </div>

        <section className="worker-detail settings-exec-layout__detail" aria-label={detailLabel}>
          <WorkerDetailIdentity
            executorClass={activeClass}
            title={detailLabel}
            description={profile.enabled ? `已启用 · ${modelLabel}` : `已停用 · ${modelLabel}`}
            trailing={isSoon ? <span className="worker-badge">即将支持</span> : undefined}
            enableControl={
              <Switch
                aria-label={profile.enabled ? '停用' : '启用'}
                aria-checked={profile.enabled}
                checked={profile.enabled}
                disabled={pending || isSoon}
                onChange={() => void toggle()}
              />
            }
          />

          <WorkerSettingsCard>
            <div className="worker-actions settings-exec-layout__actions">
              <Button
                variant="filled"
                disabled={pending || isSoon}
                loading={busy === 'local'}
                onClick={() => void applyLocal()}
              >
                {busy === 'local' ? '正在配置本机…' : LOCAL_LABEL}
              </Button>
              <Button
                variant="default"
                disabled={pending || isSoon}
                loading={busy === 'remote'}
                data-copied={flash === 'remote' ? 'true' : undefined}
                onClick={() => void copyRemote()}
              >
                {flash === 'remote' ? '已复制' : REMOTE_LABEL}
              </Button>
            </div>

            <Alert
              variant={status?.error ? 'light' : 'default'}
              color={status?.error ? 'blocked' : 'pivot'}
              className={`worker-status settings-exec-layout__status${status?.error ? ' is-error' : ''}`}
              role="status"
              aria-live="polite"
            >
              {status?.text ?? ''}
            </Alert>

            {fallbackCommand ? (
              <div className="worker-fallback settings-exec-fallback" aria-label="本机配置命令回落">
                <div className="worker-fallback__head settings-exec-fallback__head">
                  <span>本机一键未完成时，可复制命令到本机终端手动执行。</span>
                  <Button variant="default" size="xs" data-copied={flash === 'fallback' ? 'true' : undefined} onClick={() => void copyFallbackCommand()}>
                    {flash === 'fallback' ? '已复制' : '复制命令'}
                  </Button>
                </div>
                <ScrollArea.Autosize mah={180} type="auto">
                  <pre className="worker-remote__preview settings-exec-remote__preview" tabIndex={0}>{fallbackCommand}</pre>
                </ScrollArea.Autosize>
              </div>
            ) : null}

            {remote ? (
              <div className="worker-remote settings-exec-remote" aria-label="远程配置说明预览">
                <div className="worker-remote__head settings-exec-remote__head">
                  <div className="settings-row__label">
                    <b>远程配置说明</b>
                    <span>仅在复制远程说明后显示；本机一键不会走剪贴板。</span>
                  </div>
                  <Button variant="default" disabled={pending} data-copied={flash === 'preview' ? 'true' : undefined} onClick={() => void recopyRemote()}>
                    {flash === 'preview' ? '已复制' : '再次复制'}
                  </Button>
                </div>
                <p className="worker-remote__meta settings-exec-remote__meta">
                  适用工具类：{classNames(remote.classes)}
                  {expiry ? ` · 接入码有效期至 ${expiry}（北京时间），仅一次` : ''}
                </p>
                <ScrollArea.Autosize mah={280} type="auto">
                  <pre className="worker-remote__preview settings-exec-remote__preview" tabIndex={0} aria-label="远程配置说明全文">{remote.prompt}</pre>
                </ScrollArea.Autosize>
              </div>
            ) : null}
          </WorkerSettingsCard>
        </section>
      </div>
      <ExecutorCatalog
        opened={catalogOpen}
        added={classes}
        onClose={() => setCatalogOpen(false)}
        onJoin={joinClass}
        onSelect={selectClass}
      />
    </div>
  )
}
