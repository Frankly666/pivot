import { createPortal } from 'react-dom'
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import ListChecks from 'kubai-icons-react/line/icons/list-checks'
import Sliders from 'kubai-icons-react/line/icons/sliders'
import Terminal from 'kubai-icons-react/line/icons/terminal'
import { Check, ChevronDown } from 'lucide-react'
import { lineIcon } from '../../ui/KubaiIcon'
import { Conversation } from '../../ui/RailIcons'
import { ModeBadgeIcon } from '../../ui/ModeBadgeIcon'
import type { DailyMode } from '../../contracts/daily'
import { computeFloatingPosition, listenOutsideScrollDismiss } from '../../ui/floatingCollision'

type ModeIcon = React.ComponentType<{ readonly size?: number; readonly strokeWidth?: number; readonly className?: string; readonly 'aria-hidden'?: boolean }>

export interface DailyModeOption {
  readonly value: DailyMode
  readonly label: string
  readonly desc: string
  readonly icon: ModeIcon
}

export const DAILY_MODE_OPTIONS: readonly DailyModeOption[] = [
  { value: 'codex', label: '工作执行', desc: '读写工作区文件、运行机器命令、办公与配置一站完成', icon: lineIcon(Terminal) },
  { value: 'agent', label: '配置助手', desc: '检查配置，确认变更卡后生效', icon: lineIcon(Sliders) },
  { value: 'plan', label: '规划', desc: '只读检查配置并给出方案', icon: lineIcon(ListChecks) },
  { value: 'chat', label: '纯问答', desc: '仅纯对话，不运行命令或修改配置', icon: Conversation },
]

export const DAILY_MODE_META: Record<DailyMode, { placeholder: string; hint: string; welcomeTitle: string; welcomeDesc: string }> = {
  codex: {
    placeholder: '输入办公需求、代码任务、机器命令或配置目标…',
    hint: '工作执行模式 · 可直接读写工作区、运行机器命令、管理任务与配置',
    welcomeTitle: '交给我来直接处理',
    welcomeDesc: '支持读写工作区文件、在本机运行命令、处理办公与开发任务，也能一键诊断和配置 Pivot。',
  },
  chat: {
    placeholder: '输入问题，或添加一份资料…',
    hint: '问答模式 · 仅用于对话，不会创建任务或修改配置',
    welcomeTitle: '想聊点什么？',
    welcomeDesc: '提问后会保存在历史对话中。可切换左下角模式进入工作执行或配置助手。',
  },
  plan: {
    placeholder: '描述想调整的配置，我先只读分析给方案…',
    hint: '规划模式 · 只读检查配置，不会生成变更卡或触发 Super Agent',
    welcomeTitle: '先做配置规划',
    welcomeDesc: '我会只读查看模型、执行器、节点与能力库状态，给出可执行方案。',
  },
  agent: {
    placeholder: '说你想配置什么（模型、执行器、节点、技能…）',
    hint: 'Agent 模式 · 先查再提议，点击卡片确认后才生效（不触发 Super Agent）',
    welcomeTitle: '对话配置 Pivot',
    welcomeDesc: '直接说出目标，我会检查真实状态并生成可确认的变更卡片。',
  },
}

export function DailyModePicker({ value, onChange, disabled }: {
  readonly value: DailyMode
  readonly onChange: (mode: DailyMode) => void
  readonly disabled?: boolean
}) {
  const menuId = useId()
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [activeValue, setActiveValue] = useState<DailyMode>(value)
  const [placement, setPlacement] = useState<{ left: number; top: number; maxHeight: number; flip: boolean; originX: string; originY: string } | null>(null)
  const current = DAILY_MODE_OPTIONS.find(item => item.value === value) ?? DAILY_MODE_OPTIONS[0]!
  const Icon = current.icon
  const activeIndex = DAILY_MODE_OPTIONS.findIndex(item => item.value === activeValue)
  const activeOption = DAILY_MODE_OPTIONS[activeIndex >= 0 ? activeIndex : 0]!
  const optionId = (mode: DailyMode) => `${menuId}-${mode}`

  const closeMenu = (restoreFocus = false) => {
    setOpen(false)
    if (restoreFocus) triggerRef.current?.focus({ preventScroll: true })
  }
  const chooseMode = (mode: DailyMode) => {
    onChange(mode)
    setActiveValue(mode)
    closeMenu(true)
  }

  useLayoutEffect(() => {
    if (!open) return
    const measure = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const cardRect = typeof triggerRef.current?.closest === 'function'
        ? triggerRef.current.closest('.native-chat-composer-card')?.getBoundingClientRect()
        : undefined
      const anchor = cardRect
        ? {
            left: rect.left,
            right: rect.right,
            width: rect.width,
            top: Math.min(rect.top, cardRect.top),
            bottom: Math.max(rect.bottom, cardRect.bottom),
            height: Math.max(rect.bottom, cardRect.bottom) - Math.min(rect.top, cardRect.top),
          }
        : rect
      const placed = computeFloatingPosition({
        trigger: anchor,
        floating: { width: Math.min(284, window.innerWidth - 32), height: 268 },
        viewport: { width: window.innerWidth, height: window.innerHeight },
        placement: 'bottom-start',
        inset: 16,
        gap: 8,
      })
      const flip = placed.placement.startsWith('top')
      setPlacement({
        left: placed.left,
        top: flip ? anchor.top - 8 : placed.top,
        maxHeight: placed.maxHeight,
        flip,
        originX: placed.originX,
        originY: placed.originY,
      })
    }
    const onPointer = (event: Event) => {
      const target = event.target as Node
      if (!rootRef.current?.contains(target) && !menuRef.current?.contains(target)) setOpen(false)
    }
    measure()
    const stopScroll = listenOutsideScrollDismiss(menuRef.current, () => setOpen(false), triggerRef.current)
    document.addEventListener('pointerdown', onPointer, true)
    window.addEventListener('resize', measure)
    return () => {
      stopScroll()
      document.removeEventListener('pointerdown', onPointer, true)
      window.removeEventListener('resize', measure)
    }
  }, [open])

  useEffect(() => {
    if (!open) setPlacement(null)
  }, [open])
  useEffect(() => {
    if (!open) setActiveValue(value)
  }, [value, open])

  const handleKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      event.stopPropagation()
      closeMenu(true)
      return
    }
    if (!open && (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault()
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const currentIndex = DAILY_MODE_OPTIONS.findIndex(item => item.value === value)
        const delta = event.key === 'ArrowDown' ? 1 : -1
        setActiveValue(DAILY_MODE_OPTIONS[(currentIndex + delta + DAILY_MODE_OPTIONS.length) % DAILY_MODE_OPTIONS.length]!.value)
      } else setActiveValue(value)
      setOpen(true)
      return
    }
    if (!open) return
    const index = DAILY_MODE_OPTIONS.findIndex(item => item.value === activeValue)
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const delta = event.key === 'ArrowDown' ? 1 : -1
      const next = DAILY_MODE_OPTIONS[(index + delta + DAILY_MODE_OPTIONS.length) % DAILY_MODE_OPTIONS.length]!
      setActiveValue(next.value)
      return
    }
    if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      setActiveValue(DAILY_MODE_OPTIONS[event.key === 'Home' ? 0 : DAILY_MODE_OPTIONS.length - 1]!.value)
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      chooseMode(activeValue)
    }
  }

  const menu = open && placement ? (
    <div ref={menuRef} id={menuId} className="daily-mode__menu" data-flip={placement.flip ? 'true' : undefined} role="listbox" aria-label="对话模式"
      aria-activedescendant={optionId(activeOption.value)} tabIndex={-1}
      style={{ position: 'fixed', left: placement.left, top: placement.top, maxHeight: placement.maxHeight, transformOrigin: `${placement.originX} ${placement.originY}`, transform: placement.flip ? 'translateY(-100%)' : undefined }}>
      {DAILY_MODE_OPTIONS.map(item => {
        const ItemIcon = item.icon
        const selected = item.value === value
        return (
          <button key={item.value} id={optionId(item.value)} type="button" role="option" aria-selected={selected}
            aria-current={item.value === activeOption.value ? 'true' : undefined}
            className={`daily-mode__option${selected ? ' is-selected' : ''}`} data-kubai-trigger=""
            onMouseMove={() => setActiveValue(item.value)}
            onClick={() => chooseMode(item.value)}>
            <ModeBadgeIcon icon={ItemIcon} size="md" active={selected} className="daily-mode__option-badge" />
            <span className="daily-mode__option-copy">
              <strong>{item.label}</strong>
              <small>{item.desc}</small>
            </span>
            {selected && <Check size={14} aria-hidden className="daily-mode__option-check" />}
          </button>
        )
      })}
    </div>
  ) : null

  return (
    <div className="daily-mode" ref={rootRef} data-daily-mode={value} onKeyDown={handleKey}>
      <button ref={triggerRef} type="button" className="daily-mode__trigger" data-kubai-trigger="" disabled={disabled}
        role="combobox" aria-label={`切换对话模式（当前：${current.label}）`} aria-haspopup="listbox"
        aria-expanded={open} aria-controls={menuId} aria-activedescendant={open ? optionId(activeOption.value) : undefined}
        onClick={() => { setActiveValue(value); setOpen(v => !v) }}>
        <ModeBadgeIcon icon={Icon} size="sm" />
        <span>{current.label}</span>
        <ChevronDown size={12} strokeWidth={1.7} className="daily-mode__chevron" aria-hidden />
      </button>
      {menu && typeof document !== 'undefined' && document.body && import.meta.env.MODE !== 'test' ? createPortal(menu, document.body) : menu}
    </div>
  )
}
