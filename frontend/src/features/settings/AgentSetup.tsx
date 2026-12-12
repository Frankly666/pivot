import { useEffect, useRef, useState } from 'react'
import { Button, ScrollArea } from '@mantine/core'
import type { KernelTransport } from '../../lib/transport'
import type { ExecutorProfileDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import { CATALOG_LABELS } from './executorCatalog'
import { friendlyModelLabel } from './ExecutorAgentIcon'

const COPIED_FLASH_MS = 2400
interface Status {
  readonly text: string
  readonly error: boolean
}

interface RemoteCopy {
  readonly prompt: string
  readonly classes: readonly string[]
  readonly expiresAt: string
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

export function AgentSetup({ activeClass, transport, profile }: {
  activeClass: string
  transport: KernelTransport
  profile: ExecutorProfileDto
}) {
  const [mode, setMode] = useState<'local' | 'remote' | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState<'local' | 'remote' | null>(null)
  const [remote, setRemote] = useState<RemoteCopy | null>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const [fallbackCommand, setFallbackCommand] = useState<string | null>(null)
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const alive = useRef(true)

  const pending = busy !== null
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      if (flashTimer.current) clearTimeout(flashTimer.current)
    }
  }, [])

  const markCopied = (flashKey: string) => {
    setFlash(flashKey)
    if (flashTimer.current) clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => { if (alive.current) setFlash(null) }, COPIED_FLASH_MS)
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
        setStatus({ text: `已在本机接好 Magpie 并登记执行节点：「${label}」（${modelLabel}）。`, error: false })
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
        markCopied('preview')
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

  return (
    <div className="agent-setup">
      <div className="agent-line">
        <strong>接入执行节点</strong>
        {(['local', 'remote'] as const).map((key) => <button type="button" key={key}
          disabled={pending} aria-expanded={mode === key}
          onClick={() => { setStatus(null); setMode(mode === key ? null : key) }}>
          {key === 'local' ? '本机配置' : '远程接入'}
        </button>)}
      </div>
      {mode === 'local' && <div className="agent-line">
        <span>在控制面所在机器配置执行器并登记节点。</span>
        <button type="button" disabled={pending} onClick={() => void applyLocal()}>确认配置本机</button>
      </div>}
      {mode === 'remote' && !remote && <div className="agent-line">
        <span>生成一次性接入说明，仅发给受信任的执行节点。</span>
        <button type="button" disabled={pending} onClick={() => void copyRemote()}>生成并复制说明</button>
      </div>}
      {status && <p role={status.error ? 'alert' : 'status'}>{status.text}</p>}
      {mode === 'local' && fallbackCommand ? (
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

      {mode === 'remote' && remote ? (
        <div className="worker-preview-block settings-exec-remote" aria-label="远程配置说明预览">
          <div className="worker-preview-block__head settings-exec-remote__head">
            <span>远程配置说明</span>
            <Button variant="default" size="xs" disabled={pending} data-copied={flash === 'preview' ? 'true' : undefined} onClick={() => void recopyRemote()}>
              {flash === 'preview' ? '已复制' : '再次复制'}
            </Button>
          </div>
          <p className="settings-exec-remote__meta worker-collection__cell--muted">
            执行器 {classNames(remote.classes)}
            {expiry ? ` · 接入码有效期至 ${expiry}（北京时间），仅一次` : ''}
          </p>
          <ScrollArea.Autosize mah={280} type="auto">
            <pre className="worker-preview settings-exec-remote__preview" tabIndex={0} aria-label="远程配置说明全文">{remote.prompt}</pre>
          </ScrollArea.Autosize>
        </div>
      ) : null}
    </div>
  )
}
