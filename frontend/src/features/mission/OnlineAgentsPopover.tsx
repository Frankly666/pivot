import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CheckCircle2, ChevronRight } from 'lucide-react'
import type { WorkerNodeDto } from '../../contracts/api'
import { onlineReadyAgents } from '../shell/DesktopStatusBar'
import { nodeIssue, reportsAdapter } from '../settings/workerReadiness'
import { computeFloatingPosition, listenOutsideScrollDismiss } from '../../ui/floatingCollision'
import { shortModelId } from './composerModels'
import './onlineAgentsPopover.css'

export interface OnlineAgentsPopoverProps {
  readonly readyAgentCount?: number
  readonly mainModel?: string
  readonly workers?: readonly WorkerNodeDto[]
  readonly onOpenExecutors?: () => void
}

export function OnlineAgentsPopover({ readyAgentCount, mainModel, workers = [], onOpenExecutors }: OnlineAgentsPopoverProps) {
  const [open, setOpen] = useState(false)
  const [position, setPosition] = useState({ left: 0, top: 0, originX: 'right', originY: 'top' })
  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const agents = useMemo(() => {
    const now = Date.now()
    return onlineReadyAgents(workers, now).map(id => {
      const node = workers.find(item => !nodeIssue(item, now) && reportsAdapter(item, id))
      const version = node?.labels?.[`executor:${id}`]
      return { id, node, version: typeof version === 'string' ? version : '' }
    })
  }, [workers])

  const place = () => {
    const trigger = triggerRef.current
    if (!trigger) return
    const rect = trigger.getBoundingClientRect()
    const placed = computeFloatingPosition({ trigger: rect, floating: { width: 318, height: 270 },
      viewport: { width: window.innerWidth, height: window.innerHeight }, placement: 'bottom-end', gap: 8, inset: 16 })
    setPosition({
      left: Number.isFinite(placed.left) ? placed.left : 0,
      top: Number.isFinite(placed.top) ? placed.top : 0,
      originX: placed.originX,
      originY: placed.originY,
    })
  }
  const close = (restoreFocus = false) => {
    setOpen(false)
    if (restoreFocus) triggerRef.current?.focus()
  }
  const toggle = () => { if (!open) place(); setOpen(value => !value) }
  useEffect(() => {
    if (open) place()
    const dismiss = listenOutsideScrollDismiss(panelRef.current, () => close(), triggerRef.current)
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Element)) return
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return
      close()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !open) return
      event.preventDefault(); event.stopPropagation(); close(true)
    }
    const onBlur = () => close()
    const onFocusIn = (event: FocusEvent) => {
      const target = event.target
      if (target instanceof Element && (panelRef.current?.contains(target) || triggerRef.current?.contains(target))) return
      close()
    }
    const onResize = () => place()
    // Window capture runs before the host's document Escape handler, so the
    // popover closes first and the next Escape can close the global stage.
    window.addEventListener('keydown', onKey, true)
    document.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('blur', onBlur)
    window.addEventListener('focusin', onFocusIn, true)
    window.addEventListener('resize', onResize)
    return () => {
      dismiss(); window.removeEventListener('keydown', onKey, true); document.removeEventListener('pointerdown', onPointerDown, true)
      window.removeEventListener('blur', onBlur); window.removeEventListener('focusin', onFocusIn, true); window.removeEventListener('resize', onResize)
    }
  }, [open])
  const label = readyAgentCount && readyAgentCount > 0 ? `${readyAgentCount} 个 Agent 就绪` : (mainModel ? shortModelId(mainModel) : '查看环境')
  const panel = open && typeof document !== 'undefined' ? createPortal(
    <div ref={panelRef} className="online-agents-popover" role="dialog" aria-label="在线执行器与路由策略"
      style={{ left: position.left, top: position.top, transformOrigin: `${position.originX} ${position.originY}` }}>
      <div className="online-agents-popover__head"><strong>在线执行器与路由策略</strong><span>自动路由</span></div>
      <div className="online-agents-popover__model"><span>主脑默认模型</span><span dir="auto">{mainModel ? shortModelId(mainModel) : '未设置'}</span></div>
      <div className="online-agents-popover__list" aria-label="在线 Agent">
        {agents.length ? agents.map(agent => <div className="online-agents-popover__agent" key={agent.id}>
          <CheckCircle2 size={14} aria-hidden="true" /><span className="online-agents-popover__agent-main"><b>{agent.id}</b><small>{agent.node?.name || agent.node?.id || '在线节点'}{agent.version ? ` · ${agent.version}` : ''}</small></span>
        </div>) : <p className="online-agents-popover__empty">暂无在线 Agent，请先接入执行节点。</p>}
      </div>
      <button type="button" className="online-agents-popover__action" onClick={() => { close(); onOpenExecutors?.() }}>
        <span>管理执行器与模型</span><ChevronRight size={14} aria-hidden="true" />
      </button>
    </div>, document.body) : null
  return <><button ref={triggerRef} type="button" className="orca-global-pill" data-ok={agents.length > 0 ? 'true' : undefined}
    aria-expanded={open} aria-haspopup="dialog" title="查看在线执行器与路由策略" onClick={toggle}>
    <i className="orca-global-pill__dot" aria-hidden="true" /><span>{label}</span>
  </button>{panel}</>
}
