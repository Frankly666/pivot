import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Button, MantineProvider, ScrollArea } from '@mantine/core'
import '@mantine/core/styles/default-css-variables.css'
import '@mantine/core/styles/UnstyledButton.css'
import '@mantine/core/styles/Button.css'
import '@mantine/core/styles/ScrollArea.css'
import { pivotTheme } from '../../theme/pivotTheme'
import { CheckCircle2, Eye, EyeOff, Laptop, Radio, RefreshCw, ShieldAlert } from 'lucide-react'
import type { KernelTransport } from '../../lib/transport'
import type { ExecutorProfileDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import { isLocalTool } from './workerReadiness'
import type { Recheck } from './AgentDetection'
import { CATALOG_LABELS } from './executorCatalog'
import { friendlyModelLabel } from './ExecutorAgentIcon'

const COPIED_FLASH_MS = 2400
export const setupErrors: Record<string, string> = {
  CLI_MISSING: '目标机未检测到该命令行工具。点击「一键接入」可尝试自动安装并接入。',
  CLI_INSTALL_FAILED: '自动安装未完成，请打开下方安装指南手动安装后再点「一键接入」。',
  CLI_UNUSABLE: '目标机找到了命令，但它无法以工作机的运行环境启动。请核对安装后重试。',
  GATEWAY_NOT_LOCAL: '控制服务未配置同机 Magpie，请先核对网关设置。',
  GATEWAY_AUTH_REQUIRED: '这台工作机没有可复用的 Magpie 网关授权。请先在 Magpie 和控制服务核对授权。',
  CURSOR_AUTH_REQUIRED: 'Cursor CLI 不支持经 Magpie 网关接入，请先在终端运行 cursor-agent login 或配置 CURSOR_API_KEY 后再点「一键接入」。',
  MODEL_NOT_AVAILABLE: '目标机 Magpie 的模型目录不可用或缺少所选模型，请在 Magpie 核对授权后重试。',
  PROFILE_NOT_READY: '当前档案未启用只读任务，或选择了当前派单不支持的模型。请核对配置；未切换模型。',
  LOCAL_CONFIG_CONFLICT: '检测到已有工作机配置或配置冲突，未覆盖。请继续使用已有节点，或核对目标机配置。',
  ENROLLMENT_DENIED: '无法登记或复用节点。请核对接入码、节点暂停或撤销状态。',
  MANAGED_WORKER_BUSY: '已有工作机占用受管配置，未重复启动。请核对节点状态。',
  WORKER_START_FAILED: '已保留配置，工作机启动失败。请核对目标机后重试。',
  UNSUPPORTED_HOST: '受管工作机仅支持以普通用户运行的 macOS 或 Linux。',
}
interface Status {
  readonly text: string
  readonly error: boolean
  readonly tracked?: boolean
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

export type SetupRoute = 'local' | 'remote'

export function AgentSetup({ activeClass, transport, profile, localReady, managedOnline, modelReady, onRecheck, setup, visible }: {
  setup?: { route: SetupRoute }
  visible: boolean
  localReady: boolean
  modelReady: boolean
  managedOnline?: boolean
  onRecheck?: Recheck
  activeClass: string
  transport: KernelTransport
  profile: ExecutorProfileDto
}) {
  const inFlight = useRef(false)
  const [mode, setMode] = useState<SetupRoute | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState<'local' | 'remote' | null>(null)
  const [showPrompt, setShowPrompt] = useState(false)
  const [remote, setRemote] = useState<RemoteCopy | null>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const alive = useRef(true)

  const pending = busy !== null
  // A guide shortcut opens the same review step as the manual route. Only
  // the second, explicit confirmation may write configuration or mint a code.
  useLayoutEffect(() => {
    setShowPrompt(false)
    if (!visible) {
      setMode(null)
      return
    }
    if (!setup) return
    if (!inFlight.current) setMode(setup.route)
    const frame = requestAnimationFrame(() => {
      const root = panel.current
      const button = root?.querySelector<HTMLButtonElement>('[data-setup-confirm]:enabled')
      const focus = button ?? root
      focus?.focus({ preventScroll: true })
      focus?.scrollIntoView?.({ block: 'center' })
    })
    return () => cancelAnimationFrame(frame)
  }, [visible, setup])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      if (flashTimer.current) clearTimeout(flashTimer.current)
    }
  }, [])

  useEffect(() => {
    if (!remote) return
    const timer = setTimeout(() => {
      setRemote(null)
      setShowPrompt(false)
      setStatus({ text: '接入码已过期，请按需重新生成。', error: true })
    }, Math.max(0, Date.parse(remote.expiresAt) - Date.now()))
    return () => clearTimeout(timer)
  }, [remote])

  const markCopied = (flashKey: string) => {
    setFlash(flashKey)
    if (flashTimer.current) clearTimeout(flashTimer.current)
    flashTimer.current = setTimeout(() => { if (alive.current) setFlash(null) }, COPIED_FLASH_MS)
  }

  const applyLocal = async () => {
    if (inFlight.current || !localReady || (!modelReady && activeClass !== 'cursor') || !isLocalTool(activeClass)) return
    inFlight.current = true
    setBusy('local')
    setStatus({ text: '正在配置本机…', error: false })
    try {
      const result = await transport.localExecutorSetup([activeClass], uid('cmd'), true, true)
      if (!alive.current) return
      const label = CATALOG_LABELS[activeClass] ?? activeClass
      const modelId = result.models?.[activeClass] || profile.model
      const modelLabel = friendlyModelLabel(modelId)
      if (result.ok && (result.stage === 'online_unverified' || result.stage === 'waiting_for_worker')) {
        const since = Date.parse(result.observation_since ?? '')
        const worker = result.worker_id && Number.isFinite(since) ? { id: result.worker_id, since, classId: activeClass } : undefined
        setStatus({ text: `「${label}」已配置（${modelLabel}），等待这台工作机上报。尚未验证模型调用。`, error: false, tracked: !!worker })
        onRecheck?.(worker)
      } else if (result.stage === 'configuring') {
        setStatus({ text: '这台工作机正在配置，未重复发起。请稍后复查。', error: false })
      } else {
        setStatus({ text: setupErrors[result.error ?? ''] ?? '未完成配置，请核对目标机与 Magpie 状态。', error: true })
      }
    } catch {
      if (alive.current) setStatus({ text: '未能配置。请确认从控制服务所在机器的主人工作台操作，再检查节点状态。', error: true })
    } finally {
      inFlight.current = false
      if (alive.current) setBusy(null)
    }
  }

  const copyRemote = async () => {
    if (inFlight.current || remote || (!modelReady && activeClass !== 'cursor') || !isLocalTool(activeClass)) return
    inFlight.current = true
    setBusy('remote')
    setStatus({ text: '正在生成说明…', error: false })
    const names = classNames([activeClass])
    try {
      const created = await transport.createJoinCode([activeClass], '')
      if (!alive.current) return
      if (!created.prompt || !created.classes.includes(activeClass)
        || !(Date.parse(created.expires_at) > Date.now())) throw new Error()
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
    } catch {
      if (alive.current) setStatus({ text: '远程接入说明生成失败。请检查控制服务和接入码余量。', error: true })
    } finally {
      inFlight.current = false
      if (alive.current) setBusy(null)
    }
  }

  const recopyRemote = async () => {
    if (!remote || Date.parse(remote.expiresAt) <= Date.now()) return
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
    <div className="agent-setup p2-agent-setup" tabIndex={-1} ref={panel} aria-label="确认接入方式" role="group">
      <div className="agent-line agent-setup__head">
        <div className="agent-setup__title">
          <strong>接入执行节点</strong>
          <span>{pending ? '正在处理…' : '先选择接入方式，再在下一步明确确认。'}</span>
        </div>
        <div className="agent-setup__actions">
          {onRecheck && status && (
            <button type="button" className="agent-setup__quiet" aria-label="复查工作机节点状态" disabled={pending} onClick={() => onRecheck()}>
              <RefreshCw size={16} aria-hidden="true" />
              复查节点
            </button>
          )}
          {(['local', 'remote'] as const).map((key) => <button type="button" key={key}
            className={`agent-setup__mode${mode === key ? ' is-active' : ''}`}
            aria-label={key === 'local' ? '选择本机配置方式' : '选择远程接入方式'}
            disabled={pending} aria-expanded={mode === key}
            onClick={() => { setShowPrompt(false); setStatus(null); setMode(mode === key ? null : key) }}>
            {key === 'local' ? <Laptop size={16} aria-hidden="true" /> : <Radio size={16} aria-hidden="true" />}
            {key === 'local' ? '本机配置' : '远程接入'}
          </button>)}
        </div>
      </div>
      {mode === 'local' && <div className="agent-line agent-confirm">
        <span>{!localReady ? `仅能在控制服务所在机器的主人工作台接入 ${CATALOG_LABELS[activeClass] ?? activeClass}。` :
          activeClass === 'cursor' ? 'Cursor CLI 需先在终端完成 cursor-agent login 或配置 CURSOR_API_KEY；点击后将校验登录状态并接入工作机。' :
          !modelReady ? '请先刷新模型目录，选择已验证的执行模型。' :
          `未安装时会先尝试按官方方式安装 ${CATALOG_LABELS[activeClass] ?? activeClass}，再以隔离配置连接本机 Magpie 启动只读工作机。不会改动全局配置。`}</span>
        <button type="button" aria-label="一键配置并接入本机工作机" data-setup-confirm="local"
          disabled={pending || !localReady || (!modelReady && activeClass !== 'cursor')} aria-busy={busy === 'local'} onClick={() => void applyLocal()}>
          一键配置本机
        </button>
      </div>}
      {mode === 'remote' && !remote && <div className="agent-line agent-confirm">
        <span>{modelReady ? `将为 ${CATALOG_LABELS[activeClass]} 生成并复制含一次性接入码的说明，只发给受信任的 macOS 或 Linux 节点。执行说明可能同步文件。macOS 仅限首次接入，Linux 可能重启已有工作机，请先核对。` : '请先刷新模型目录，选择已验证的执行模型。'}</span>
        <button type="button" aria-label="生成并复制远程工作机接入说明" data-setup-confirm="remote"
          disabled={pending || !modelReady} aria-busy={busy === 'remote'} onClick={() => void copyRemote()}>
          生成并复制说明
        </button>
      </div>}
      {status && <p className={`agent-setup__status${status.error ? ' is-error' : ''}`}
        role={status.error ? 'alert' : 'status'} aria-live={status.error ? 'assertive' : 'polite'} aria-atomic="true">
        {status.error ? <ShieldAlert size={16} aria-hidden="true" /> : <CheckCircle2 size={16} aria-hidden="true" />}
        <span>{status.tracked && managedOnline ? '只读工作机已上线，已接入 Pivot。还未验证接单和模型调用，可在工作页发送一条只读测试。' : status.text}</span>
      </p>}
      {mode === 'remote' && remote ? (
        <MantineProvider theme={pivotTheme} env={import.meta.env.MODE === 'test' ? 'test' : undefined}>
          <div className="worker-preview-block settings-exec-remote p2-agent-setup__preview" aria-label="远程配置说明预览">
            <div className="worker-preview-block__head settings-exec-remote__head">
              <span>远程配置说明</span>
              <Button variant="default" size="xs" aria-label="再次复制远程接入说明" disabled={pending} data-copied={flash === 'preview' ? 'true' : undefined} onClick={() => void recopyRemote()}>
                {flash === 'preview' ? '已复制' : '再次复制'}
              </Button>
            </div>
            <p className="settings-exec-remote__meta worker-collection__cell--muted">
              执行器 {classNames(remote.classes)}
              {expiry ? ` · 接入码有效期至 ${expiry}（北京时间），仅一次` : ''}
            </p>
            <button type="button" className="p2-agent-setup__peek" aria-label={showPrompt ? '隐藏远程接入说明' : '查看远程接入说明'} aria-expanded={showPrompt} onClick={() => setShowPrompt(show => !show)}>
              {showPrompt ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
              {showPrompt ? '隐藏说明' : '查看说明（含接入码）'}
            </button>
            {showPrompt && <ScrollArea.Autosize mah={280} type="auto">
              <pre className="worker-preview settings-exec-remote__preview" tabIndex={0} aria-label="远程配置说明全文">{remote.prompt}</pre>
            </ScrollArea.Autosize>}
          </div>
        </MantineProvider>
      ) : null}
    </div>
  )
}
