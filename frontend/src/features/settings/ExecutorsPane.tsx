/** 设置「执行机」：按工具类预设卡片组织，不展示机器清单。远程配置说明在此按类复制、可预览。 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ExecutorProfileDto, ExecutorProfileRequest, ExecutorProfilesDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'
import '../../styles/settings-executors.css'

const CLASS_LABELS: Readonly<Record<string, string>> = { 'claude-code': 'Claude Code', codex: 'Codex', pi: 'Pi' }
const FALLBACK_CLASSES: readonly string[] = ['claude-code', 'codex', 'pi']
const FALLBACK_PROFILE: ExecutorProfileDto = {
  model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash', allowed_access: ['readonly'],
  max_concurrent: 1, timeout_s: 900, effort: 'low', heartbeat_interval_s: 5, enabled: true,
}
const REMOTE_LABEL = '复制远程配置说明'
const COPIED_FLASH_MS = 2400

type CopyKind = 'command' | 'prompt'

interface Status {
  readonly text: string
  readonly error: boolean
  readonly forClass: string | null
}

interface RemoteCopy {
  readonly prompt: string
  readonly classes: readonly string[]
  readonly expiresAt: string
}

/** 档案响应里去掉只读的 updated_at，PUT 只提交协议要求的字段。 */
function editable(profile: ExecutorProfileDto): ExecutorProfileRequest {
  return {
    model: profile.model, fallback_model: profile.fallback_model, allowed_access: [...profile.allowed_access],
    max_concurrent: profile.max_concurrent, timeout_s: profile.timeout_s, effort: profile.effort,
    heartbeat_interval_s: profile.heartbeat_interval_s, enabled: profile.enabled,
  }
}

export function classNames(classes: readonly string[]): string {
  return classes.map((cls) => CLASS_LABELS[cls] ?? cls).join('、')
}

/** 接入码有效期按用户时区（Asia/Shanghai）显示。 */
export function formatExpiry(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(date)
}

/** 剪贴板不可用时退回到临时输入框选中复制；仍不落地任何缓存。 */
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

export default function ExecutorsPane({ transport: injected }: ScreenProps & { readonly transport?: KernelTransport }) {
  const fallback = useMemo(() => new KernelTransport(), [])
  const transport = injected ?? fallback
  const [profiles, setProfiles] = useState<ExecutorProfilesDto | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [remote, setRemote] = useState<RemoteCopy | null>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    void transport.fetchExecutorProfiles()
      .then((data) => { if (alive.current) setProfiles(data) })
      .catch((cause: unknown) => {
        if (alive.current) setStatus({ text: `档案加载失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true, forClass: null })
      })
    return () => {
      alive.current = false
      if (flashTimer.current) clearTimeout(flashTimer.current)
    }
  }, [transport])

  const classes = profiles?.known_classes?.length ? profiles.known_classes : FALLBACK_CLASSES
  const view = profiles?.profiles ?? {}
  const enabledClasses = classes.filter((cls) => (view[cls] ?? FALLBACK_PROFILE).enabled)

  const markCopied = (flashKey: string) => {
    setFlash(flashKey)
    if (flashTimer.current) clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => { if (alive.current) setFlash(null) }, COPIED_FLASH_MS)
  }

  const toggle = async (cls: string) => {
    const profile = view[cls] ?? FALLBACK_PROFILE
    setBusy(cls)
    try {
      const saved = await transport.putExecutorProfile(cls, { ...editable(profile), enabled: !profile.enabled }, uid('cmd'))
      if (!alive.current) return
      setProfiles((current) => current ? { ...current, profiles: { ...current.profiles, [cls]: saved } } : current)
      setStatus({ text: `「${CLASS_LABELS[cls] ?? cls}」已${saved.enabled ? '启用' : '停用'}。`, error: false, forClass: `class:${cls}` })
    } catch (cause) {
      if (alive.current) setStatus({ text: `切换失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true, forClass: `class:${cls}` })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  const copyFor = async (selected: readonly string[], kind: CopyKind, key: string) => {
    if (!selected.length) { setStatus({ text: '请先启用至少一个工具类。', error: true, forClass: key }); return }
    setBusy(key)
    const names = classNames(selected)
    try {
      const created = await transport.createJoinCode(selected, '')
      const text = created[kind]
      let copied = true
      try {
        await copyText(text)
      } catch {
        copied = false
      }
      if (!alive.current) return
      if (kind === 'prompt') {
        setRemote({ prompt: text, classes: created.classes?.length ? created.classes : selected, expiresAt: created.expires_at })
      }
      if (copied) {
        markCopied(`${key}:${kind}`)
        setStatus({
          text: kind === 'command'
            ? `已复制「${names}」本机配置命令，粘贴到本机终端执行即可。`
            : `已复制「${names}」远程配置说明，请粘贴给远程机器上的 AI，由它完成配置。`,
          error: false, forClass: key,
        })
      } else {
        setStatus({
          text: kind === 'command'
            ? '本机配置命令已生成，但未能写入剪贴板，请稍后重试。'
            : '远程配置说明已生成，但未能写入剪贴板，请在下方预览中手动选中复制。',
          error: true, forClass: key,
        })
      }
    } catch (cause) {
      if (alive.current) setStatus({ text: `复制失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true, forClass: key })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  const recopyRemote = async () => {
    if (!remote) return
    try {
      await copyText(remote.prompt)
      if (!alive.current) return
      markCopied('preview:prompt')
      setStatus({ text: `已再次复制「${classNames(remote.classes)}」远程配置说明（沿用同一接入码）。`, error: false, forClass: 'preview' })
    } catch {
      if (alive.current) setStatus({ text: '未能写入剪贴板，请在下方预览中手动选中复制。', error: true, forClass: 'preview' })
    }
  }

  const remoteButtonText = (key: string) => (flash === `${key}:prompt` ? '已复制' : REMOTE_LABEL)
  const expiry = remote ? formatExpiry(remote.expiresAt) : ''

  return (
    <div>
      <p className="settings-exec-hint">按工具类一键接入 Magpie 并形成执行机；远程机器复制「远程配置说明」交给那边的 AI 完成配置。同一工具类下可以有多台执行机，这里不逐台列出。以后新增工具，只需再加一张同类卡片。</p>
      <div className="settings-exec-list" role="group" aria-label="工具类预设">
        {classes.map((cls) => {
          const profile = view[cls] ?? FALLBACK_PROFILE
          const key = `class:${cls}`
          const pending = busy !== null
          return (
            <section key={cls} className="settings-exec-card" aria-label={CLASS_LABELS[cls] ?? cls}>
              <div className="settings-row">
                <div className="settings-row__label"><b>{CLASS_LABELS[cls] ?? cls}</b><span>{profile.enabled ? `已启用 · ${profile.model}` : '已停用'}</span></div>
                <div className="settings-row__actions">
                  <Button aria-pressed={profile.enabled} disabled={pending} onClick={() => void toggle(cls)}>{profile.enabled ? '停用' : '启用'}</Button>
                </div>
              </div>
              <div className="settings-exec-card__row">
                <div className="settings-exec-card__actions">
                  <Button tone="primary" disabled={pending} onClick={() => void copyFor([cls], 'command', key)}>一键本机配置</Button>
                  <Button disabled={pending} data-copied={flash === `${key}:prompt` ? 'true' : undefined} onClick={() => void copyFor([cls], 'prompt', key)}>{remoteButtonText(key)}</Button>
                </div>
              </div>
              <p className={`settings-exec-card__status${status?.forClass === key && status.error ? ' is-error' : ''}`} role="status" aria-live="polite">{status?.forClass === key ? status.text : ''}</p>
            </section>
          )
        })}
      </div>
      <div className="settings-row">
        <div className="settings-row__label"><b>一键配置全部已启用类</b><span>一次生成包含所有已启用工具类的命令或远程配置说明。</span></div>
        <div className="settings-row__actions">
          <Button disabled={busy !== null} onClick={() => void copyFor(enabledClasses, 'command', 'all')}>一键本机配置</Button>
          <Button disabled={busy !== null} data-copied={flash === 'all:prompt' ? 'true' : undefined} onClick={() => void copyFor(enabledClasses, 'prompt', 'all')}>{remoteButtonText('all')}</Button>
        </div>
      </div>
      <p className={`settings-exec-card__status${status?.error ? ' is-error' : ''}`} role="status" aria-live="polite">{status?.forClass === 'all' || (status?.forClass === null && status.error) ? status.text : ''}</p>

      <section className="settings-exec-remote" aria-label="远程配置说明">
        <div className="settings-exec-remote__head">
          <div className="settings-row__label">
            <b>远程配置说明</b>
            <span>说明由控制面统一维护：写明远程机器经 Magpie 接入、与本机同一套模型管线，不需要单独登录各 CLI。</span>
          </div>
          {remote ? (
            <div className="settings-row__actions">
              <Button disabled={busy !== null} data-copied={flash === 'preview:prompt' ? 'true' : undefined} onClick={() => void recopyRemote()}>{flash === 'preview:prompt' ? '已复制' : '再次复制'}</Button>
            </div>
          ) : null}
        </div>
        {remote ? (
          <>
            <p className="settings-exec-remote__meta">
              适用工具类：{classNames(remote.classes)}
              {expiry ? ` · 接入码有效期至 ${expiry}（北京时间），仅一次` : ''}
            </p>
            <pre className="settings-exec-remote__preview" tabIndex={0} aria-label="远程配置说明全文">{remote.prompt}</pre>
          </>
        ) : (
          <p className="settings-exec-remote__empty">点击任一工具类的「{REMOTE_LABEL}」，这里会显示说明全文，便于核对后再交给远程机器上的 AI。</p>
        )}
        <p className={`settings-exec-card__status${status?.forClass === 'preview' && status.error ? ' is-error' : ''}`} role="status" aria-live="polite">{status?.forClass === 'preview' ? status.text : ''}</p>
      </section>
    </div>
  )
}
