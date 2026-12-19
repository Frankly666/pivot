// Only invoked by test_onboarding_browser.py, which owns both loopback sockets.
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { pathToFileURL } from 'node:url'

const [origin, mode, home, python] = process.argv.slice(2)
assert.match(origin, /^http:\/\/guide\.pivot\.test:\d+$/)
const { chromium } = await import(pathToFileURL(process.env.PIVOT_PLAYWRIGHT_MODULE))
const mobile = mode === 'phone'
const live = mode === 'live'
const browser = await chromium.launch({
  executablePath: process.env.PIVOT_ONBOARDING_CHROMIUM || undefined,
  args: ['--no-proxy-server', '--host-resolver-rules=MAP guide.pivot.test 127.0.0.1, MAP * ~NOTFOUND'],
})
const context = await browser.newContext({
  viewport: mobile ? { width: 390, height: 844 } : { width: 1360, height: 880 },
  colorScheme: mode === 'desktop' ? 'dark' : 'light', isMobile: mobile, hasTouch: mobile,
  serviceWorkers: 'block', reducedMotion: mobile ? 'reduce' : 'no-preference',
})
await context.route('**/*', r => r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
const p = await context.newPage()
const errors = []
p.on('pageerror', e => errors.push(e.message))
p.setDefaultTimeout(12000)
const click = name => p.getByRole('button', { name, exact: true }).first().click()
const fill = (name, value) => p.locator('input[name=' + name + ']').fill(value)
const password = randomUUID()
const check = async () => {
  await p.waitForFunction(() => {
    const ring = document.querySelector('.pv-focus')
    const tip = document.querySelector('.pv-tour')
    if (!ring || ring.hidden || !tip || ring.getAnimations().length || tip.getAnimations().length) return false
    const r = ring.getBoundingClientRect(), t = tip.getBoundingClientRect()
    return r.width > 0 && r.height > 0 && t.left >= 0 && t.top >= 0 && t.right <= innerWidth && t.bottom <= innerHeight
      && (t.bottom <= r.top || t.top >= r.bottom || t.left >= r.right || t.right <= r.left)
  })
}
let worker
try {
  const response = await p.goto(origin + '/pivot2/')
  assert.equal(response.status(), 200)
  assert.equal(response.headers()['www-authenticate'], undefined)
  for (const path of ['api/v1/user/snapshot', 'api/v1/user/stream', 'api/v1/user/cloud/companion', '/magpie/']) {
    assert.equal(await p.evaluate(async url => (await fetch(url)).status, path), 401)
  }
  if (mobile) assert.equal(await p.locator('.pv-map use').evaluate(el => getComputedStyle(el).display), 'none')
  await click('开始设置')
  await p.reload()
  const code = execFileSync(python, ['-I', '-B', 'pivot_cloud/access.py', 'code', '--state', home], { encoding: 'utf8' })
  await fill('code', code.trim().split(' ').at(-1))
  if (mobile) {
    await click('暂时跳过密码')
    await p.locator('[name=risk]').check()
    await click('我已了解风险，继续')
  } else {
    await fill('password', password)
    await fill('repeat', password)
    await click('设置密码并继续')
  }
  await click('验证并使用')
  if (live) {
    await p.getByText(/已验证并保存/).waitFor({ timeout: 46000 })
    await click('继续')
  } else {
    await p.locator('[role=alert]').filter({ hasText: '供应商' }).waitFor()
    assert.equal(await p.locator('.pv-ok').count(), 0)
    await click('先跳过模型设置')
  }
  await click('检查执行机')
  if (live) {
    const download = p.waitForEvent('download')
    await p.getByText('下载只读 Worker').click()
    const file = home + '/worker.pyz'
    await (await download).saveAs(file)
    await click('生成一次性接入码')
    const code = await p.locator('[data-pair-code]').textContent()
    worker = spawn(python, ['-I', file], { env: { HOME: home, PATH: process.env.PATH, LANG: 'en_US.UTF-8' } })
    worker.stdin.end(code + '\n')
    await p.getByText('执行机已连接').waitFor({ timeout: 30000 })
    await click('认识工作台')
  } else {
    await click('另一台电脑')
    await p.getByText(/ssh -N/).waitFor()
    await click('先看工作台')
  }
  for (let i = 0; i < 8; i++) {
    const stop = p.locator('[data-tour-stop="' + i + '"]')
    await stop.waitFor()
    if (i === 3) { await p.reload(); await stop.waitFor() }
    await check()
    if (i === 2) {
      if (mobile) await p.locator('[aria-controls=work-panel]').click()
      await p.locator('[data-full-dispatch]').click()
      await p.getByText('和主脑对话', { exact: true }).waitFor()
      await check()
      if (mobile) await p.locator('[data-guide=close-dispatch]').click()
      else await click('下一步')
    } else if (i === 5 && mobile) {
      await click('更多')
      await p.locator('[data-space=schedules]').click()
    } else if (i === 1) await p.keyboard.press('ArrowRight')
    else await click(i === 7 ? '试一试' : '下一步')
  }
  if (live) {
    await click('发送给主脑')
    await p.locator('.pv-track').waitFor()
    await p.reload()
    await p.getByText('第一份报告到了').waitFor({ timeout: 120000 })
    await click('查看完整报告')
    assert.match(await p.locator('.pv-report').textContent(), /45/)
    await click('查看任务详情')
    await p.locator('[data-orca-chat-panel][data-right-drawer=task]').waitFor()
  } else {
    await click('先去工作台')
    await p.locator('[data-mc=app-rail]').waitFor()
  }
  assert.deepEqual(errors, [])
} finally {
  worker?.kill()
  await browser.close()
}
