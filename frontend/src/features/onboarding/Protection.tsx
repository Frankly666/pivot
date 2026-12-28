import { KeyRound, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { owner, type Access } from './access'
import { Command, Frame } from './Frame'

function ownerAccessCommand(action: 'code' | 'recover') {
  return `sudo -u pivot2 sh -c 'R=$(systemctl show -p WorkingDirectory --value pivot2-v1 2>/dev/null); R=\${R%/app}; for d in "$R" /srv/pivot /srv/pivot-prod; do [ -x "$d/runtime/bin/python" ] && R="$d" && break; done; S=/var/lib/pivot2-v1-updater/current/pivot_cloud/access.py; [ -f "$S" ] || S="$R/app/pivot_cloud/access.py"; exec "$R/runtime/bin/python" -I -B "$S" ${action} --state "$R/state"'`
}

export function Protection({ access, update, close }: {
  access: Access, update: (value: Access) => void, close?: () => void
}) {
  const claim = access.mode === 'claim'
  const password = access.mode === 'password'
  const login = password && !access.authorized
  const pair = access.mode === 'paired' && !access.authorized
  const [skip, setSkip] = useState(false)
  const [error, warn] = useState('')
  const [busy, setBusy] = useState(false)
  const set = !login && !pair && !skip
  const action = login ? 'login' : pair ? 'pair' : set ? 'set' : claim ? 'skip' : 'disable'
  const title = login ? '欢迎回来' : pair ? '配对这台设备' : claim ? '保护你的工作台'
    : skip ? '关闭密码保护' : password ? '修改访问密码' : '设置访问密码'
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const data = new FormData(event.currentTarget)
    const read = (key: string) => String(data.get(key) ?? '')
    if (set && read('password') !== read('repeat')) return warn('两次输入的密码不一致。')
    setBusy(true)
    warn('')
    try {
      const next = await owner({ action, code: read('code').trim(), current: read('current'),
        password: read('password'), risk: read('risk') })
      const checked = await owner()
      if (!checked.authorized || checked.mode !== next.mode) throw new Error('未能保留登录状态，请允许本站 Cookie，并检查入口配置后刷新。')
      update(checked)
    } catch (e) { warn(e instanceof Error && !(e instanceof TypeError) ? e.message : '连接中断，请刷新后重试。') }
    finally { setBusy(false) }
  }
  return <Frame compact step={claim ? 2 : undefined} back={busy ? undefined : close}>
    <div className="pv-step pv-protect" data-mode={action}>
      <div className="pv-symbol">{login ? <KeyRound size={24} aria-hidden="true" /> : <ShieldCheck size={24} aria-hidden="true" />}</div>
      <h1 aria-live="polite">{title}</h1>
      <p>{login ? '输入访问密码，继续上次的工作。' : pair ? '此工作台未设密码。配对后，旧设备会立即失效。'
        : password ? skip ? '其他设备会立即退出，只保留此浏览器。' : '修改后，其他设备会立即退出。' : claim ? '先确认你是这台服务器的主人，再为对话和任务设置密码。' : '保存后，其他设备需要用新密码登录。'}</p>
      <form className="pv-form" onSubmit={submit} aria-busy={busy}>
        {(claim || pair) && <>
          <label>主人确认码<input maxLength={64} required type="password" name="code" autoComplete="one-time-code" placeholder="从部署服务器获取" /></label>
          <details className="pv-details"><summary>如何获取确认码？</summary>
            <p>在部署服务器的终端运行下方命令，把显示的确认码填到上方。确认码约 10 分钟内有效。</p>
            <Command>{ownerAccessCommand('code')}</Command>
          </details>
        </>}
        {password && <label>{login ? '访问密码' : '当前密码'}<input type="password" name="current" maxLength={256} autoComplete="current-password" required /></label>}
        {set && <>
          <label>{claim ? '设置访问密码' : '新密码'}<input name="password" type="password" minLength={12} maxLength={256} autoComplete="new-password" required placeholder="至少 12 个字符，建议用一句话" /></label>
          <label>确认密码<input name="repeat" type="password" maxLength={256} autoComplete="new-password" required /></label>
        </>}
        {skip && <label className="pv-risk"><input type="checkbox" name="risk" value="understood" required />
          我知道，能使用此浏览器的人都能访问数据并派发任务。仅信任此浏览器 30 天，换设备需要重新配对。</label>}
        {error && <p className="pv-error" role="alert">{error}</p>}
        <button className="pv-primary pv-form__submit" type="submit" disabled={busy} aria-busy={busy}>{busy ? '正在确认…' : login ? '登录 Pivot' : pair ? '确认配对' : skip ? '我已了解风险，继续' : claim ? '设置密码并继续' : '保存密码'}</button>
        {!login && !pair && (password || claim) && <button type="button" className="pv-quiet pv-form__secondary" disabled={busy} onClick={() => { setSkip(!skip); warn('') }}>
          {skip ? '返回设置密码' : claim ? '暂时跳过密码' : '关闭密码保护'}</button>}
        {!claim && close && <button type="button" className="pv-quiet pv-form__secondary" disabled={busy} onClick={close}>取消</button>}
        {login && <details className="pv-details"><summary>忘记密码？</summary><p>在服务器停止 pivot2-v1 服务，运行本地恢复命令，按提示确认，再启动服务。所有设备都会退出，数据保留。</p>
          <Command>{ownerAccessCommand('recover')}</Command></details>}
      </form>
    </div>
  </Frame>
}
