import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, X } from 'lucide-react'

const stops = [
  ['[data-space="work"]', '从「工作」开始', '这里能回到任务看板。试着点一下高亮的入口，或用下方按钮继续。'],
  ['[data-mission-column] > header', '跟踪每件事', '从待办到完成，任务卡随进度移动。打开卡片就能看执行记录、报告和需要你决定的事项。'],
  ['[data-full-dispatch], [aria-controls="work-panel"]', '把需求交给 Super Agent', '从快捷派活展开主脑对话。当前内网版普通对话用于问答，最后一步会单独演示只读派发。'],
  ['[data-space="chat"]', '日常对话', '这里适合随手问问题、整理思路，不会创建后台任务。'],
  ['[data-space="plugins"]', '探索插件', '插件定义任务的输入和产物。「设置」中的工具与技能可以扩展 Agent 的能力。'],
  ['[data-space="schedules"]', '安排定时任务', '让重复事项按时运行，回到这里查看每次执行记录。'],
  ['[data-rail-settings]', '管理模型与执行机', '在「执行器与模型」查看 Agent 与节点上报。到「安全与记忆」更改密码、退出或重看引导。'],
  ['[data-guide="version"]', '留意版本与更新', '在设置顶部查看版本。支持网页升级的实例可以在这里检查更新。现在试一次真实派发。'],
] as const
export const lastStop = stops.length - 1

export function place(target: DOMRect, width: number, height: number, vw: number, vh: number) {
  const margin = 12, gap = 20
  const cx = target.x + target.width / 2, cy = target.y + target.height / 2
  const clamp = (v: number, cap: number) => Math.max(margin, Math.min(cap - margin, v))
  const horizontal = clamp(cx - width / 2, vw - width)
  const vertical = clamp(cy - height / 2, vh - height)
  if (target.bottom + gap + height <= vh - margin) return { left: horizontal, top: target.bottom + gap, side: 'top' }
  if (target.top - gap - height >= margin) return { left: horizontal, top: target.top - gap - height, side: 'bottom' }
  if (target.right + gap + width <= vw - margin) return { left: target.right + gap, top: vertical, side: 'left' }
  if (target.left - gap - width >= margin) return { left: target.left - gap - width, top: vertical, side: 'right' }
  return { left: horizontal, top: cy < vh / 2 ? vh - height - margin : margin, side: '' }
}

export function Tour({ index, move, pause }: { index: number, move: (to: number) => void, pause: () => void }) {
  const bubble = useRef<HTMLElement>(null)
  const focus = useRef<HTMLDivElement>(null)
  const [selector, title, text] = stops[index]
  const [more, setMore] = useState(false)
  const [panelClosed, setPanelClosed] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const advance = (next: number) => {
    if (index === 2) {
      document.querySelector<HTMLButtonElement>('[data-guide="close-dispatch"], [data-guide="close-panel"]')?.click()
    }
    move(next)
  }
  useLayoutEffect(() => {
    const panel = bubble.current!, ring = focus.current!
    let id = 0, prior = ''
    panel.focus({ preventScroll: true })
    function track() {
      const visible = (el: HTMLElement) => {
        const r = el.getBoundingClientRect()
        if (!(r.width && r.height) || r.x < -2 || r.y < -2 || r.bottom > innerHeight + 2 || r.right > innerWidth + 2
          || el.closest('[inert],[aria-hidden="true"]')) return false
        const style = getComputedStyle(el)
        if (style.display === 'none' || style.visibility === 'hidden') return false
        // A compact board keeps the rail in the DOM while a full-screen drawer
        // is open. Ignore anything physically covered by that drawer.
        const centerX = r.left + r.width / 2, centerY = r.top + r.height / 2
        const top = document.elementsFromPoint(centerX, centerY).find(node => !node.closest('.pv-guide'))
        return !!top && el.contains(top)
      }
      const find = (query: string) => [...document.querySelectorAll<HTMLElement>(query)].find(visible)
      const composer = index === 2 && find('[data-orca-chat-panel][data-right-drawer="global"] [data-native-chat-composer-input]')
      const target = composer || find(selector)
      const overflow = !target && index >= 3 && index < lastStop && find('[data-rail-more]')
      const rect = (target || overflow || undefined)?.getBoundingClientRect()
      const w = panel.offsetWidth, h = panel.offsetHeight
      const key = [rect?.x, rect?.y, rect?.width, rect?.height, w, h, innerWidth, innerHeight, !!overflow, !!composer].join()
      if (key !== prior) {
        prior = key
        setMore(!!overflow)
        setPanelClosed(target?.getAttribute('aria-controls') === 'work-panel')
        setDrawerOpen(!!composer)
        ring.hidden = !rect
        const box = rect || new DOMRect(innerWidth / 2, innerHeight / 3, 0, 0)
        const pos = place(box, w, h, innerWidth, innerHeight)
        const x = Math.max(2, box.left - 5), y = Math.max(2, box.top - 5)
        Object.assign(ring.style, { left: x + 'px', top: y + 'px',
          width: Math.min(innerWidth - 2, box.right + 5) - x + 'px',
          height: Math.min(innerHeight - 2, box.bottom + 5) - y + 'px' })
        Object.assign(panel.style, { left: pos.left + 'px', top: pos.top + 'px' })
        panel.dataset.side = rect ? pos.side : ''
        panel.style.setProperty('--tip-x', Math.max(18, Math.min(w - 18, box.x + box.width / 2 - pos.left)) + 'px')
        panel.style.setProperty('--tip-y', Math.max(18, Math.min(h - 18, box.y + box.height / 2 - pos.top)) + 'px')
      }
      id = requestAnimationFrame(track)
    }
    track()
    return () => cancelAnimationFrame(id)
  }, [selector, index])
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return
      if (e.key === 'Escape') { e.stopPropagation(); pause() }
      if (!bubble.current?.contains(e.target as Node)) return
      if (e.key === 'ArrowLeft') advance(index - 1)
      if (e.key === 'ArrowRight') advance(index + 1)
    }
    const clicked = (e: MouseEvent) => {
      if (!(e.target instanceof Element) || index === lastStop || index === 1) return
      const hit = e.target.closest(selector)
      if (index === 2) {
        if (e.isTrusted && e.target.closest('[data-guide="close-dispatch"]')) move(index + 1)
      } else if (hit) move(index + 1)
    }
    document.addEventListener('keydown', key, true)
    document.addEventListener('click', clicked)
    return () => { document.removeEventListener('keydown', key, true); document.removeEventListener('click', clicked) }
  }, [selector, index, move, pause])
  const heading = drawerOpen ? '和主脑对话' : title
  return <div className="pv-guide">
    <div className="pv-focus" ref={focus} />
    <aside className="pv-tour" ref={bubble} tabIndex={-1} aria-label="认识工作台" data-tour-stop={index}>
      <header>
        <small>认识工作台　{index + 1} / {stops.length}</small>
        <button type="button" className="pv-tour__close" aria-label="暂停引导" onClick={pause}><X size={16} aria-hidden="true" /></button>
      </header>
      <section key={index} aria-live="polite">
        <h2>{heading}</h2>
        <p>{more && '先打开「更多」。'}{drawerOpen ? '在这里描述目标。现在不用发送，点右上角关闭就能继续。' : panelClosed ? '打开「项目与快捷派活」，再点输入框右上角的箭头，就能和主脑对话。' : text}</p>
      </section>
      <footer>
        <button type="button" className="pv-tour__quiet" onClick={() => advance(index - 1)}><ArrowLeft size={16} aria-hidden="true" />上一步</button>
        <button type="button" className="pv-tour__quiet" onClick={() => advance(stops.length)}>跳过</button>
        <button type="button" className="pv-primary" onClick={() => advance(index + 1)}>{index === lastStop ? '试一试' : '下一步'}<ArrowRight size={16} aria-hidden="true" /></button>
      </footer>
    </aside>
  </div>
}
