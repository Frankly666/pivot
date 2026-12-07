/** 设置「执行机」：按工具类预设卡片组织，不展示机器清单。 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ExecutorProfileDto, ExecutorProfileRequest, ExecutorProfilesDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import { KernelTransport } from '../../lib/transport'
import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'

const CLASS_LABELS: Readonly<Record<string, string>> = { 'claude-code': 'Claude Code', codex: 'Codex', pi: 'Pi' }
const FALLBACK_CLASSES: readonly string[] = ['claude-code', 'codex', 'pi']
const FALLBACK_PROFILE: ExecutorProfileDto = {
  model: 'workbuddy/hy4std', fallback_model: 'workbuddy/hy4flash', allowed_access: ['readonly'],
  max_concurrent: 1, timeout_s: 900, effort: 'low', heartbeat_interval_s: 5, enabled: true,
}

interface Status {
  readonly text: string
  readonly error: boolean
  readonly forClass: string | null
}

/** 档案响应里去掉只读的 updated_at，PUT 只提交协议要求的字段。 */
function editable(profile: ExecutorProfileDto): ExecutorProfileRequest {
  return {
    model: profile.model, fallback_model: profile.fallback_model, allowed_access: [...profile.allowed_access],
    max_concurrent: profile.max_concurrent, timeout_s: profile.timeout_s, effort: profile.effort,
    heartbeat_interval_s: profile.heartbeat_interval_s, enabled: profile.enabled,
  }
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
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    void transport.fetchExecutorProfiles()
      .then((data) => { if (alive.current) setProfiles(data) })
      .catch((cause: unknown) => {
        if (alive.current) setStatus({ text: `档案加载失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true, forClass: null })
      })
    return () => { alive.current = false }
  }, [transport])

  const classes = profiles?.known_classes?.length ? profiles.known_classes : FALLBACK_CLASSES
  const view = profiles?.profiles ?? {}
  const enabledClasses = classes.filter((cls) => (view[cls] ?? FALLBACK_PROFILE).enabled)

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

  const copyFor = async (selected: readonly string[], kind: 'command' | 'prompt', key: string) => {
    if (!selected.length) { setStatus({ text: '请先启用至少一个工具类。', error: true, forClass: key }); return }
    setBusy(key)
    try {
      const created = await transport.createJoinCode(selected, '')
      await copyText(created[kind])
      if (alive.current) setStatus({ text: kind === 'command' ? '本机配置命令已复制，粘贴到终端执行即可。' : '远程提示词已复制，粘贴给远程机器即可。', error: false, forClass: key })
    } catch (cause) {
      if (alive.current) setStatus({ text: `复制失败：${cause instanceof Error ? cause.message : '请稍后重试'}`, error: true, forClass: key })
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  return (
    <div>
      <p className="settings-exec-hint">按工具类一键接入 Magpie 并形成执行机；远程复制提示词即可。以后新增工具，只需再加一张同类卡片。</p>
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
                  <Button disabled={pending} onClick={() => void copyFor([cls], 'prompt', key)}>复制远程提示词</Button>
                </div>
              </div>
              <p className={`settings-exec-card__status${status?.forClass === key && status.error ? ' is-error' : ''}`} role="status" aria-live="polite">{status?.forClass === key ? status.text : ''}</p>
            </section>
          )
        })}
      </div>
      <div className="settings-row">
        <div className="settings-row__label"><b>一键配置全部已启用类</b><span>一次生成包含所有已启用工具类的命令或提示词。</span></div>
        <div className="settings-row__actions">
          <Button disabled={busy !== null} onClick={() => void copyFor(enabledClasses, 'command', 'all')}>一键本机配置</Button>
          <Button disabled={busy !== null} onClick={() => void copyFor(enabledClasses, 'prompt', 'all')}>复制远程提示词</Button>
        </div>
      </div>
      <p className={`settings-exec-card__status${status?.error ? ' is-error' : ''}`} role="status" aria-live="polite">{status?.forClass === 'all' || (status?.forClass === null && status.error) ? status.text : ''}</p>
    </div>
  )
}
