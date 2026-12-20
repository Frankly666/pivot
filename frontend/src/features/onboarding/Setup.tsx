import { useEffect, useState } from 'react'
import { ArrowRight, Check, Download, ExternalLink, RefreshCw, Server, AudioLines, WifiOff } from 'lucide-react'
import { hasNativeMagpie } from '../../lib/cloud'
import { requestUuid } from '../../lib/ids'
import { KernelTransport } from '../../lib/transport'
import { directoryLabel, parseExecutorStatus, readExecutorStatus, readProbeFailure, readStatus } from '../settings/CloudSetup'
import ExecutorAgentIcon from '../settings/ExecutorAgentIcon'
import { EXECUTOR_CATALOG, GUIDES } from '../settings/executorCatalog'
import { Command, Frame } from './Frame'

const base = '/pivot2/api/v1/user/cloud/'
const models = ['workbuddy/hy4std', 'workbuddy/hy4flash']

async function cloud<T>(path: string, data?: object): Promise<T> {
  const r = await fetch(base + path, {
    cache: 'no-store', mode: 'same-origin', redirect: 'error', method: data ? 'POST' : 'GET',
    body: data && JSON.stringify(data), headers: { 'Content-Type': 'application/json',
      'X-Pivot-Intent': 'cloud', 'X-Command-Id': requestUuid() },
  })
  if (!r.ok) throw new Error(r.status === 429 ? '请在上次验证 20 秒后再试。'
    : r.status === 422 ? await readProbeFailure(r)
    : r.status === 409 ? path === 'verify' ? '目录发生变化，请刷新后重新选择。' : '待用接入码已达上限，请稍后重试。'
      : '无法连接工作台，请检查网络或重新登录。')
  return r.json()
}

export async function inspect(refresh = false) {
  if (refresh) await new KernelTransport().fetchSettings(true)
  const [model, raw, setup] = await Promise.all([readStatus(), readExecutorStatus(),
    cloud<{ port: number, ready: boolean, existing: boolean, example: string }>('setup')])
  const nodes = parseExecutorStatus(raw)
  if (!nodes) throw new Error('执行机状态无法确认，请重试。')
  return { ...setup, model, nodes }
}
export type Facts = Awaited<ReturnType<typeof inspect>>
export const verified = (facts: Facts) => !!(facts.model.selected && facts.model.verified_at)
export const compatible = (facts: Facts) => verified(facts) && models.includes(facts.model.selected!)
export const firstGap = (facts: Facts) => !compatible(facts) ? 3 : !facts.ready ? 4 : 6

export function Setup({ step, initial, go, pause }: {
  step: number, initial: Facts, go: (step: number, facts: Facts) => void, pause: () => void
}) {
  const [facts, set] = useState(initial)
  const [selected, choose] = useState('')
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const [offline, setOffline] = useState(false)
  const [code, show] = useState('')
  const [remote, setRemote] = useState(false)
  const model = facts.model
  const choice = selected || (verified(facts) ? model.selected : models.find(m => model.models.includes(m))) || ''
  const tested = verified(facts) && model.selected === choice
  const next = (n: number) => go(n, facts)
  const ready = !offline && facts.ready && Date.parse(facts.nodes.valid_until) > Date.now()
  useEffect(() => {
    if (busy || step === 3) return
    let active = true
    let timer: number
    const refresh = async () => {
      try {
        const value = await inspect()
        if (active) { set(value); setOffline(false); if (value.ready) show('') }
      } catch { if (active) setOffline(true) }
      if (active) timer = window.setTimeout(refresh, 5000)
    }
    void refresh()
    return () => { active = false; window.clearTimeout(timer) }
  }, [step, busy])
  useEffect(() => {
    if (!code) return
    const timer = window.setTimeout(() => show(''), 600000)
    return () => clearTimeout(timer)
  }, [code])
  async function act(action: 'verify' | 'refresh' | 'pair') {
    wait(true)
    warn('')
    try {
      if (action === 'pair') show((await cloud<{ code: string }>('pair-worker', { confirm: true })).code)
      if (action === 'verify') await cloud('verify', { model: choice, confirm: 'test-and-select' })
      const value = await inspect(action === 'refresh')
      set(value)
      setOffline(false)
      if (!value.model.models.includes(choice)) choose('')
    } catch (e) { warn(e instanceof Error && !(e instanceof TypeError) ? e.message : '检查中断，请重试。') }
    finally { wait(false) }
  }
  return <Frame step={step} back={() => next(step - 1)} pause={pause}>
    {step === 3 && <div className="pv-step" data-step="model">
      <div className="pv-symbol"><AudioLines size={24} aria-hidden="true" /></div>
      <h1>为主脑选择模型</h1>
      <p>{model.models.length ? '选好后，Pivot 会通过 Magpie 发送一条测试消息。' : '先在 Magpie 中添加模型来源，再回来刷新目录。'}</p>
      <div className="pv-note">
        <span className="pv-note__status">
          <i className="pv-status-dot" aria-hidden="true" />
          <strong role="status">{directoryLabel(model)}</strong>
        </span>
        {hasNativeMagpie() && <a target="_blank" rel="noopener" href="/magpie/">打开 Magpie <ExternalLink size={16} aria-hidden="true" /></a>}
      </div>
      <details open={!model.models.length || undefined} className="pv-details">
        <summary>还没有模型？配置供应商</summary>
        <ol>
          <li>{hasNativeMagpie() ? '打开 Magpie' : '在部署服务器打开 Magpie 管理页'}，在「供应商」中添加 WorkBuddy。</li>
          <li>按提示登录、授权。其他供应商可在 Magpie 内填写 API 地址和密钥。</li>
          <li>启用 hy4std 或 hy4flash 后刷新目录。其他线路可用于问答。</li>
        </ol>
      </details>
      {!hasNativeMagpie() && !model.models.length && <details className="pv-details"><summary>在哪里打开 Magpie？</summary>
        <p>此实例未开启网页内嵌。在部署服务器的浏览器打开本机管理页，用官方方式登录。请勿把管理密钥发给任何人。</p>
        <code>http://127.0.0.1:{facts.port + 3}/</code></details>}
      {!!model.models.length && <div className="pv-form">
        <label>默认模型<select value={choice} disabled={busy} onChange={e => { choose(e.target.value); warn('') }}>
          <option value="" disabled>请选择模型</option>
          {[...new Set([...models.filter(m => model.models.includes(m)), ...model.models])].map(m =>
            <option key={m} value={m}>{m}{m === models[0] ? ' · 推荐' : ''}</option>)}
        </select></label>
        {tested ? <p className="pv-ok"><Check size={16} aria-hidden="true" />已验证并保存 · {model.selected}</p>
          : <small className="pv-help">收到有效回复后会保存选择。测试会使用少量额度。</small>}
        {choice && !models.includes(choice) && <p className="pv-help">这条线路可用于问答。示例任务需要 WorkBuddy 的 hy4std 或 hy4flash。</p>}
      </div>}
    </div>}
    {step === 4 && <div className="pv-step" data-step="agent">
      <div className="pv-symbol"><ExecutorAgentIcon executorClass="claude-code" size={28} /></div>
      <h1>让 Agent 接手任务</h1>
      <p>先用 Claude Code 核对一份报名清单。它只分析你提供的文字，不读取项目文件。</p>
      <div className="pv-note">
        <strong>Claude Code</strong>
        <span className={ready ? 'pv-ok' : 'pv-muted'}>{ready ? '文本助手已在线' : '内置适配器'}</span>
      </div>
      {!ready && <p>在准备运行任务的电脑上安装 <a href={GUIDES['claude-code'].url} target="_blank" rel="noopener">Claude Code <ExternalLink size={16} aria-hidden="true" /></a> 和 Magpie，登录 WorkBuddy。下一步会自动检查。</p>}
      <details className="pv-details"><summary>其他 Agent 与检测结果</summary>
        <div className="pv-agent-list">
          {EXECUTOR_CATALOG.filter(e => e.group === 'worker').map(e =>
            <div key={e.id} className="pv-agent-row">
              <p><a href={GUIDES[e.id].url} target="_blank" rel="noopener">{e.label} <ExternalLink size={16} aria-hidden="true" /></a> · {GUIDES[e.id].use}</p>
              <small>{facts.nodes.executors.find(x => x.id === e.id)?.online_nodes || 0} 台上报 · {e.id === 'claude-code' ? '支持文本助手' : '需要单独适配器'}</small>
            </div>)}
        </div>
      </details>
    </div>}
    {step === 5 && <div className="pv-step" data-step="worker">
      <div className="pv-symbol"><Server size={24} aria-hidden="true" /></div>
      <h1>{ready ? '执行机已连接' : '接入一台执行机'}</h1>
      <p>Worker 在这台电脑上运行 Agent，再把报告送回这里。</p>
      <div className="pv-note" role="status">
        <span className="pv-note__status">
          <i className="pv-status-dot" data-tone={ready ? 'ok' : 'wait'} aria-hidden="true" />
          <strong>{ready ? '文本助手在线' : '等待文本助手上报'}</strong>
        </span>
        <span>{facts.nodes.nodes.online} / {facts.nodes.nodes.total} 台在线</span>
      </div>
      {!ready && <>
        <div className="pv-switch" role="group" aria-label="执行机位置">{['部署服务器', '另一台电脑'].map((item, i) =>
          <button type="button" key={item} aria-pressed={remote === !!i} onClick={() => setRemote(!!i)}>{item}</button>)}</div>
        <ol className="pv-steps">
          <li>使用 macOS 或 Linux 普通账号。准备 Python 3.11+、Claude Code 和已授权的本机 Magpie（端口 3425）。</li>
          {remote && <li>在执行机上建立安全通道，替换最后的登录地址，并保持窗口打开。
            <Command>{`ssh -N -L 127.0.0.1:${facts.port}:127.0.0.1:${facts.port} 用户名@部署服务器`}</Command></li>}
          <li><a href={base + 'companion'} download><Download size={16} aria-hidden="true" />下载只读 Worker</a>，在下载目录打开终端，运行下方命令。
            <Command>python3 -I pivot-worker.pyz</Command></li>
          <li>输入接入码，保持窗口打开。下次只需重新运行命令。</li>
        </ol>
        {code ? <div className="pv-note pv-pair-code"><strong data-pair-code="">{code}</strong><small>一次有效 · 10 分钟</small></div>
          : <button type="button" disabled={busy} className="pv-primary" onClick={() => void act('pair')}>生成一次性接入码</button>}
        <details className="pv-details"><summary>连接不上？检查环境和权限</summary>
          <p>检查终端提示。执行机需要自己的 Magpie，请在其中授权 WorkBuddy 并启用主脑所选的模型。</p>
          <p>凭据和临时目录仅当前账号可读，保存在 ~/.config/pivot2/ 下。不要转发接入码。</p>
        </details>
      </>}
      {ready && <p className="pv-ok"><Check size={16} aria-hidden="true" />最近 90 秒有有效上报。实际执行将在最后一步验证。</p>}
    </div>}
    {(error || offline) && <p className="pv-error" role="alert">
      {offline ? <WifiOff size={16} aria-hidden="true" /> : null}
      {error || '状态未确认，请检查网络后重试。'}
    </p>}
    <footer className="pv-footer">
      <button type="button" className={step === 3 && !model.models.length ? 'pv-primary' : ''} disabled={busy} aria-busy={busy} onClick={() => void act('refresh')}>
        <RefreshCw size={16} aria-hidden="true" className={busy ? 'animate-spin' : undefined} />{busy ? '正在检查…' : step === 3 ? '刷新目录' : '重新检查'}
      </button>
      {step === 3 && !model.models.length ? null : step === 3 && !tested
        ? <button type="button" className="pv-primary" disabled={busy || !choice} aria-busy={busy} onClick={() => void act('verify')}>{busy ? '请稍候…' : '验证并使用'}</button>
        : <button type="button" className={step === 5 && !ready ? undefined : 'pv-primary'} disabled={busy} onClick={() => next(step === 3 && ready && compatible(facts) ? 6 : step + 1)}>
          {step === 5 ? ready ? '认识工作台' : '先看工作台' : step === 4 ? '检查执行机' : '继续'}<ArrowRight size={16} aria-hidden="true" /></button>}
    </footer>
    {step === 3 && !tested && <button type="button" className="pv-skip" disabled={busy} onClick={() => next(4)}>先跳过模型设置</button>}
  </Frame>
}
