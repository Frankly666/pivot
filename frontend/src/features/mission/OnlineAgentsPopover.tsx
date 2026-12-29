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
  const [position, setPosition] = useState({ left: 0, top: 0 })
  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const openTimer = useRef<number | null>(null)
  const closeTimer = useRef<number | null>(null)
  const now = Date.now()
  const agents = useMemo(() => onlineReadyAgents(workers, now).map(id => {
    const node = workers.find(item => !nodeIssue(item, now) && reportsAdapter(item, id))
    const version = node?.labels?.[`executor:${id}`]
    return { id, node, version: typeof version === 'string' ? version : '' }
  }), [workers, now])

  const place = () => {
    const trigger = triggerRef.current
    if (!trigger) return
    const rect = trigger.getBoundingClientRect()
    const placed = computeFloatingPosition({ trigger: rect, floating: { width: 318, height: 270 },
      viewport: { width: window.innerWidth, height: window.innerHeight }, placement: 'bottom-end', gap: 8, inset: 16 })
    setPosition({ left: placed.left, top: placed.top })
  }
  const cancelClose = () => { if (closeTimer.current !== null) { window.clearTimeout(closeTimer.current); closeTimer.current = null } }
  const openPopover = () => {
    cancelClose()
    if (openTimer.current !== null) window.clearTimeout(openTimer.current)
    openTimer.current = window.setTimeout(() => { openTimer.current = null; place(); setOpen(true) }, 140)
  }
  const closeLater = () => {
    if (openTimer.current !== null) { window.clearTimeout(openTimer.current); openTimer.current = null }
    cancelClose(); closeTimer.current = window.setTimeout(() => { closeTimer.current = null; setOpen(false) }, 220)
  }
  const toggle = () => { cancelClose(); if (openTimer.current !== null) window.clearTimeout(openTimer.current); if (!open) place(); setOpen(value => !value) }
  useEffect(() => {
    if (!open) return
    place()
    const dismiss = listenOutsideScrollDismiss(panelRef.current, () => setOpen(false), triggerRef.current)
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Element)) return
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return
      setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); setOpen(false); triggerRef.current?.focus() } }
    const onResize = () => place()
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('resize', onResize)
    return () => { dismiss(); document.removeEventListener('keydown', onKey); document.removeEventListener('pointerdown', onPointerDown, true); window.removeEventListener('resize', onResize) }
  }, [open])
  useEffect(() => () => { if (openTimer.current !== null) window.clearTimeout(openTimer.current); if (closeTimer.current !== null) window.clearTimeout(closeTimer.current) }, [])
  const label = readyAgentCount && readyAgentCount > 0 ? `${readyAgentCount} 个 Agent 就绪` : (mainModel ? shortModelId(mainModel) : '查看环境')
  const panel = open && typeof document !== 'undefined' ? createPortal(
    <div ref={panelRef} className="online-agents-popover" role="dialog" aria-label="在线执行器与路由策略"
      style={{ left: position.left, top: position.top }} onPointerEnter={cancelClose} onMouseEnter={cancelClose} onPointerLeave={closeLater} onMouseLeave={closeLater}>
      <div className="online-agents-popover__head"><strong>在线执行器与路由策略</strong><span>自动路由</span></div>
      <div className="online-agents-popover__model"><span>主脑默认模型</span><span dir="auto">{mainModel ? shortModelId(mainModel) : '未设置'}</span></div>
      <div className="online-agents-popover__list" aria-label="在线 Agent">
        {agents.length ? agents.map(agent => <div className="online-agents-popover__agent" key={agent.id}>
          <CheckCircle2 size={14} aria-hidden="true" /><span className="online-agents-popover__agent-main"><b>{agent.id}</b><small>{agent.node?.name || agent.node?.id || '在线节点'}{agent.version ? ` · ${agent.version}` : ''}</small></span>
        </div>) : <p className="online-agents-popover__empty">暂无在线 Agent，请先接入执行节点。</p>}
      </div>
      <button type="button" className="online-agents-popover__action" onClick={() => { setOpen(false); onOpenExecutors?.() }}>
        <span>管理执行器与模型</span><ChevronRight size={14} aria-hidden="true" />
      </button>
    </div>, document.body) : null
  return <><button ref={triggerRef} type="button" className="orca-global-pill" data-ok={agents.length > 0 ? 'true' : undefined}
    aria-expanded={open} aria-haspopup="dialog" title="查看在线执行器与路由策略" onClick={toggle} onPointerEnter={openPopover} onMouseEnter={openPopover} onPointerLeave={closeLater} onMouseLeave={closeLater}>
    <i className="orca-global-pill__dot" aria-hidden="true" /><span>{label}</span>
  </button>{panel}</>
}
