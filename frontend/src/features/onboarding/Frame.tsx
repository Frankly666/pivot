import { ArrowLeft, ArrowRight, AudioLines, Bot, Laptop, Pause } from 'lucide-react'
import { CopyButton } from '../mission/CopyButton'
import { useEffect, useRef, type ReactNode, type ComponentType } from 'react'

export function Command({ children }: { children: string }) {
  return <div className="pv-command"><code>{children}</code>
    <CopyButton text={children} label="复制命令" />
  </div>
}

export function Mark() {
  return <svg viewBox="0 0 32 32" fill="currentColor" aria-hidden="true">
    <path d="M7.5 9.2L12.5 6.4V22.8L7.5 25.6Z" />
    <path opacity=".78" d="M14.5 6.4H22.8C23.85 6.4 24.7 7.25 24.7 8.3V16.4L19.7 19.2V11.2H14.5Z" />
    <path opacity=".55" d="M14.5 14.4L18.1 12.4V19.4L14.5 21.4Z" />
  </svg>
}

export function Frame({ children, step, back, pause, compact }: {
  children: ReactNode, step?: number, back?: () => void, pause?: () => void, compact?: boolean
}) {
  const main = useRef<HTMLElement>(null)
  useEffect(() => { main.current?.focus({ preventScroll: true }) }, [step])
  return <main className="pv-start pv-guide" tabIndex={-1} ref={main}
    onKeyDown={event => { if (event.key === 'Escape' && !event.nativeEvent.isComposing) (pause ?? back)?.() }}>
    <header className="pv-topbar">
      <span className="pv-brand"><Mark /><span>Pivot</span></span>
      {pause && <button type="button" className="pv-quiet pv-pause" onClick={pause}><Pause size={16} aria-hidden="true" />稍后继续</button>}
    </header>
    <section className={compact ? 'pv-sheet pv-narrow' : 'pv-sheet'} key={step}>
      {step && step > 1 && <div className="pv-progress">
        {back && <button type="button" className="pv-icon-btn" onClick={back} aria-label="返回上一步"><ArrowLeft size={16} aria-hidden="true" /></button>}
        <span className="pv-progress__label">步骤 {step} / 7</span>
        <div className="pv-progress__bars" role="progressbar" aria-label="引导进度" aria-valuemin={1} aria-valuemax={7} aria-valuenow={step}>
          {Array.from({length: 7}, (_, i) => <i key={i} data-on={i < step} aria-hidden="true" />)}
        </div>
      </div>}
      {children}
    </section>
  </main>
}

const nodes: [ComponentType<{ size: number, strokeWidth: number }>, string][] = [
  [AudioLines, 'Magpie'], [Mark, '主脑'], [Bot, 'Agent'], [Laptop, 'Worker'],
]

export function Welcome({ start, pause }: { start: () => void, pause?: () => void }) {
  return <Frame step={1} pause={pause}>
    <div className="pv-welcome">
      <div className="pv-map" aria-hidden="true">
        <svg viewBox="0 0 480 208" preserveAspectRatio="none">
          <path id="pv-flow" d="M40 122 C134 122 114 64 182 64 S260 122 318 122 S370 80 440 80" />
          <use href="#pv-flow" />
        </svg>
        {nodes.map(([Icon, label], i) =>
          <div key={label} className={'pv-node n'+i}><span><Icon size={i===1 ? 34 : 25} strokeWidth={1.5} /></span>{label}</div>)}
      </div>
      <h1>欢迎使用 Pivot</h1>
      <p className="pv-welcome__lead">说出想法，让 AI 帮你完成任务。</p>
      <p>主脑通过 Magpie 连接模型，理解你的需求。<br />Agent 在执行机上工作，把结果带回这里。</p>
      <button className="pv-primary pv-primary--lg" onClick={start}>开始设置 <ArrowRight size={16} aria-hidden="true" /></button>
      <small>设置访问保护，连接模型和执行机</small>
    </div>
  </Frame>
}
