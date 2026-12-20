import { Activity, useCallback, useEffect, useRef, useState } from 'react'
import { Loader2, WifiOff } from 'lucide-react'
import { AppShell } from '../shell/AppShell'
import { AccessContext, owner, type Access } from './access'
import { Frame, Welcome } from './Frame'
import { Protection } from './Protection'
import { inspect, Setup, type Facts } from './Setup'
import { lastStop, Tour } from './Tour'
import { FirstTask } from './FirstTask'
import { empty, restore, type Progress } from './progress'
import { browserPreferences, tabState } from '../../lib/prefs'
import './guide.css'

export default function Onboarding() {
  const [access, update] = useState<Access>()
  const [facts, setFacts] = useState<Facts>()
  const [progress, set] = useState<Progress>(() =>
    tabState.getItem('pivot.claim.open') ? { ...empty, step: 2 } : empty)
  const [manage, managing] = useState(false)
  const [error, warn] = useState('')
  const [revision, reload] = useState(0)
  const changeVersion = useRef(0)
  const channel = useRef<BroadcastChannel | null>(null)
  const [detail, open] = useState('')
  const workspace = access?.workspace || ''
  const key = 'pivot.guide.' + workspace
  const { step, stop, paused } = progress
  const save = useCallback((value: Progress) => {
    set(value)
    if (!workspace) {
      if (value.step === 2) tabState.setItem('pivot.claim.open', '1')
      else tabState.removeItem('pivot.claim.open')
      return
    }
    try { browserPreferences.write(key, JSON.stringify(value)) } catch { /* session only */ }
  }, [key, workspace])
  const go = (n: number, value?: Facts) => {
    if (value) setFacts(value)
    save({ ...empty, step: n })
  }
  const pause = () => save({ ...progress, paused: true })
  const changed = (next: Access) => {
    changeVersion.current++
    managing(false)
    update(next)
    warn('')
    if (!next.authorized) { setFacts(undefined); set(empty) }
    else if (step === 2 && access?.authorized) go(3)
    channel.current?.postMessage('refresh')
  }
  useEffect(() => {
    let active = true
    if (typeof BroadcastChannel === 'function') channel.current = new BroadcastChannel('pivot-access')
    const check = async () => {
      try {
        const version = ++changeVersion.current
        const value = await owner()
        if (!active || version !== changeVersion.current) return
        update(value)
        if (!value.authorized && (workspace || value.mode !== 'claim')) {
          setFacts(undefined); managing(false); set(empty); open('')
        }
      } catch { if (active && !workspace) warn('暂时无法确认访问状态，请检查服务和网络。') }
    }
    const visible = () => { if (!document.hidden) void check() }
    if (channel.current) channel.current.onmessage = check
    void check()
    const timer = window.setInterval(visible, 30000)
    document.addEventListener('visibilitychange', visible)
    window.addEventListener('pageshow', visible)
    return () => {
      active = false
      channel.current?.close()
      clearInterval(timer)
      document.removeEventListener('visibilitychange', visible)
      window.removeEventListener('pageshow', visible)
    }
  }, [revision, workspace])
  useEffect(() => {
    if (!workspace) return
    tabState.removeItem('pivot.claim.open')
    let active = true
    void inspect().then(value => {
      if (active) { setFacts(value); set(restore(key, value)) }
    }).catch(() => { if (active) warn('暂时无法读取配置，重试不会更改已有数据。') })
    return () => { active = false }
  }, [workspace, key, revision])
  useEffect(() => {
    if (!detail) return
    const timer = window.setInterval(() => {
      const card = document.querySelector<HTMLElement>('[data-mission-card-id="' + CSS.escape(detail) + '"]')
      if (card) { card.click(); open('') }
    }, 150)
    const timeout = window.setTimeout(() => open(''), 5000)
    return () => { clearInterval(timer); clearTimeout(timeout) }
  }, [detail])
  if (error) return <Frame compact>
    <div className="pv-symbol"><WifiOff size={24} aria-hidden="true" /></div>
    <p className="pv-error" role="alert">{error}</p>
    <button className="pv-primary" onClick={() => { warn(''); reload(n => n + 1) }}>重新连接</button>
  </Frame>
  if (!access || (access.authorized && !facts)) return <Frame compact>
    <div className="pv-symbol"><Loader2 size={24} aria-hidden="true" className="animate-spin" /></div>
    <p role="status" className="pv-muted">正在连接 Pivot…</p>
  </Frame>
  if (!access.authorized) {
    if (access.mode === 'claim' && step !== 2) return <Welcome start={() => go(2)} />
    return <Protection key={access.mode} access={access} update={changed} close={access.mode === 'claim' ? () => go(1) : undefined} />
  }
  if (manage && !paused && step === 2) return <Protection access={access} update={changed} close={() => managing(false)} />
  if (step && !paused) {
    if (step === 1) return <Welcome start={() => go(2)} pause={pause} />
    if (step === 2) return <Frame step={2} back={() => go(1)} pause={pause}>
      <h1>{access.mode === 'password' ? '密码保护已开启' : '已信任此浏览器'}</h1>
      <p>{access.mode === 'password' ? '新设备需要密码才能进入工作台。' : '此设备无需密码就能查看数据、派发任务。建议设置密码。'}</p>
      <footer><button onClick={() => managing(true)}>管理密码</button><button onClick={() => go(3)} className="pv-primary">继续</button></footer>
    </Frame>
    if (step < 6) return <Setup key={step} initial={facts!} step={step} go={go} pause={pause} />
    if (step === 7) return <FirstTask example={facts!.example} workspace={workspace} go={go} pause={pause} finish={id => { open(id || ''); go(0) }} />
  }
  const guide = () => paused ? save({ ...progress, paused: false }) : go(1)
  const touring = step === 6 && !paused
  return <AccessContext.Provider value={{ access, paused, guide, restart: () => go(1), manage: () => managing(true),
    signOut: () => void owner({ action: 'logout' }).then(changed).catch(() => warn('未能确认退出，请检查连接后重试。')) }}>
    {manage && <Protection access={access} update={changed} close={() => managing(false)} />}
    <Activity mode={manage ? 'hidden' : 'visible'}>
      <AppShell key={touring ? stop === lastStop ? 'settings' : stop <= 2 ? 'board' : 'tour' : 'workspace'}
        initialGuideView={touring && stop === lastStop ? 'settings' : touring || detail ? 'board' : undefined} />
    </Activity>
    {touring && <Tour index={stop} pause={pause} move={index => {
      if (index < 0) go(5)
      else if (index > lastStop) go(7)
      else save({ ...progress, stop: index })
    }} />}
  </AccessContext.Provider>
}
