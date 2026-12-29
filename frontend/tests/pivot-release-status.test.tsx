import { renderToStaticMarkup } from 'react-dom/server'
import { RailDownloadStatus } from '../src/registry/RailDownloadStatus'
import { expect, it } from 'vitest'
// @ts-ignore -- Node builtin types are not in the app tsconfig; Vitest runs this file in Node.
import { readFileSync } from 'node:fs'
import { ReleaseStatusPanel, type ReleasePreview } from '../src/features/settings/ReleaseStatus'
import {
  createReleasePage, railUpdateEntry, updateFeedback, type Operation, type Phase, type View,
} from '../src/features/settings/releaseUpdateFeedback'
import {
  createReleaseScheduler, RELEASE_ACTIVE_MS, RELEASE_IDLE_MS,
} from '../src/features/settings/releasePage'

const initial: ReleasePreview = {
  state: 'unconfigured', current: null, target: null, checked_at: null, valid_until: null, findings: [],
}
const verified: ReleasePreview = {
  state: 'available',
  current: { version: '1.0.0', build_id: 'active-1258df' },
  target: { version: '1.2.0', build_id: 'newer-1657df' },
  checked_at: '2026-12-15T00:00:00Z',
  valid_until: '2026-12-15T00:10:00Z',
  findings: [],
}

const oldBuild = 'a'.repeat(40)
const newBuild = 'b'.repeat(40)
const availableView: View = {
  managed: true,
  state: 'available',
  current: { version: '1.0.0', build_id: oldBuild },
  target: { version: '1.2.0', build_id: newBuild },
  valid_until: '2099-12-15T00:10:00Z',
  operation: null,
  notes: null,
  findings: [],
  confirmation: null,
}

function makeOperation(phase: Phase, patch: Partial<Operation> = {}): Operation {
  return {
    operation_id: 'synthetic_operation_01',
    revision: 3,
    phase,
    current_build: oldBuild,
    target_build: newBuild,
    received_bytes: null,
    signed_total_bytes: null,
    reason: null,
    ...patch,
  }
}

function fakeClock() {
  let now = 0
  let nextId = 0
  const items = new Map<number, { at: number; fire: () => void }>()
  return {
    now: () => now,
    timers: {
      set(fire: () => void, delay: number) {
        const id = ++nextId
        items.set(id, { at: now + delay, fire })
        return id as unknown as ReturnType<typeof setTimeout>
      },
      clear(timer: ReturnType<typeof setTimeout>) {
        items.delete(timer as unknown as number)
      },
    },
    advance(ms: number) {
      const until = now + ms
      while (true) {
        const due = [...items.entries()]
          .filter(([, item]) => item.at <= until)
          .sort((a, b) => a[1].at - b[1].at)[0]
        if (!due) break
        const [id, item] = due
        items.delete(id)
        now = item.at
        item.fire()
      }
      now = until
    },
  }
}

async function settle(rounds = 16) {
  for (let round = 0; round < rounds; round += 1) await Promise.resolve()
}

it('does not advertise an update or invent a version without configuration', () => {
  const html = renderToStaticMarkup(<ReleaseStatusPanel preview={initial} />)
  expect(html).toContain('构建未标记')
  expect(html).toContain('未配置检查')
  expect(html).not.toContain('<button')
  expect(html).not.toContain('2.0.0')
})

it('separates running, available and cached web builds; detail only', () => {
  const html = renderToStaticMarkup(<ReleaseStatusPanel preview={verified} webBuild="ui-old-2926" />)
  expect(html).toContain('Pivot 1.0.0')
  expect(html).toContain('1.2.0')
  expect(html).toContain('界面待刷新')
  expect(html).not.toContain('active-1258df')
  expect(html).not.toContain('active-1')
  expect(html).not.toContain('ui-old-2926')
  expect(html).not.toContain('ui-old-2')
  expect(html).toContain('查看详情')
  expect(html).toContain('检查于')
  expect(html).toContain('尚未验证运行兼容性')
  expect(html).not.toContain('更新并重启')
  const unchecked = renderToStaticMarkup(<ReleaseStatusPanel preview={{ ...initial, state: 'unchecked', current: verified.current }} />)
  expect(unchecked).toContain('Pivot 1.0.0')
  expect(unchecked).not.toContain('尚未检查')
})

it('shows specific blocking plugin and a dedicated accessible details panel', () => {
  const html = renderToStaticMarkup(<ReleaseStatusPanel preview={{
    ...verified,
    state: 'blocked',
    findings: [{ code: 'plugin_runner_unsupported', plugin: 'my-custom-tool' }],
  }} />)
  expect(html).toContain('暂不可更新')
  expect(html).toContain('my-custom-tool')
  expect(html).toContain('目标版本未声明支持此插件执行器')
  expect(html).toMatch(/<dialog[^>]+aria-labelledby=/)
  expect(html).not.toContain('更新并重启')
})

it('shares one read-only scheduler between the rail and settings entries', async () => {
  const clock = fakeClock()
  let reads = 0
  const page = createReleasePage(async () => {
    reads += 1
    return availableView
  }, clock.timers, clock.now)
  const scheduler = createReleaseScheduler(page, {
    timers: clock.timers,
    visible: () => true,
    subscribeVisibility: () => () => undefined,
  })
  const stopRail = scheduler.start()
  const stopSettings = scheduler.start()
  await settle()
  expect(reads).toBe(1)
  expect(page.snapshot().available).toBe(true)

  clock.advance(RELEASE_IDLE_MS - 1)
  await settle()
  expect(reads).toBe(1)
  clock.advance(1)
  await settle()
  expect(reads).toBe(2)

  scheduler.setDialog('rail', true)
  clock.advance(RELEASE_ACTIVE_MS - 1)
  await settle()
  expect(reads).toBe(2)
  clock.advance(1)
  await settle()
  expect(reads).toBe(3)

  scheduler.setDialog('settings', true)
  scheduler.setDialog('rail', false)
  clock.advance(RELEASE_ACTIVE_MS)
  await settle()
  expect(reads).toBe(4)

  scheduler.setDialog('settings', false)
  clock.advance(RELEASE_ACTIVE_MS)
  await settle()
  expect(reads).toBe(4)
  clock.advance(RELEASE_IDLE_MS - RELEASE_ACTIVE_MS)
  await settle()
  expect(reads).toBe(5)

  stopRail()
  stopSettings()
  clock.advance(RELEASE_IDLE_MS * 2)
  await settle()
  expect(reads).toBe(5)
})

it('polls through the read-only path without opening a check or confirmation', async () => {
  const clock = fakeClock()
  let reads = 0
  const page = createReleasePage(async () => {
    reads += 1
    return availableView
  }, clock.timers, clock.now)
  const scheduler = createReleaseScheduler(page, {
    timers: clock.timers,
    visible: () => true,
    subscribeVisibility: () => () => undefined,
  })
  const stop = scheduler.start()
  await settle()
  expect(reads).toBe(1)
  expect(page.snapshot().checking).toBe(false)
  expect(page.snapshot().notice).toBe('')
  expect(page.snapshot().confirmation).toBeNull()

  clock.advance(RELEASE_IDLE_MS)
  await settle()
  expect(reads).toBe(2)
  expect(page.snapshot().available).toBe(true)
  expect(page.snapshot().checking).toBe(false)
  expect(page.snapshot().confirmation).toBeNull()
  stop()
})

it('pauses in the background and expires the proof before the resume read', async () => {
  const clock = fakeClock()
  let visible = true
  let reads = 0
  const calls: string[] = []
  const changeListeners: Array<() => void> = []
  const page = createReleasePage(async () => {
    reads += 1
    calls.push('read')
    return availableView
  }, clock.timers, clock.now)
  const expire = page.expireProof
  page.expireProof = () => { calls.push('expire'); expire() }
  const scheduler = createReleaseScheduler(page, {
    timers: clock.timers,
    visible: () => visible,
    subscribeVisibility: listener => { changeListeners.push(listener); return () => undefined },
  })
  const stop = scheduler.start()
  await settle()
  expect(reads).toBe(1)
  expect(page.snapshot().available).toBe(true)

  calls.length = 0
  visible = false
  changeListeners.forEach(listener => listener())
  clock.advance(60_000)
  await settle()
  expect(reads).toBe(1)
  expect(page.snapshot().available).toBe(false)

  calls.length = 0
  visible = true
  changeListeners.forEach(listener => listener())
  await settle()
  expect(reads).toBe(2)
  expect(page.snapshot().available).toBe(true)
  expect(calls).toEqual(['expire', 'read'])

  clock.advance(RELEASE_IDLE_MS - 1)
  await settle()
  expect(reads).toBe(2)
  clock.advance(1)
  await settle()
  expect(reads).toBe(3)
  stop()
})

it('backs off failed reads exponentially up to 60s and resets after recovery', async () => {
  const clock = fakeClock()
  let offline = true
  let reads = 0
  const page = createReleasePage(async () => {
    reads += 1
    if (offline) throw new Error('offline')
    return availableView
  }, clock.timers, clock.now)
  const scheduler = createReleaseScheduler(page, {
    timers: clock.timers,
    visible: () => true,
    subscribeVisibility: () => () => undefined,
  })
  const stop = scheduler.start()
  await settle()
  expect(reads).toBe(1)
  expect(page.snapshot().available).toBe(false)

  for (const delay of [14_000, 28_000, 56_000, 60_000, 60_000]) {
    clock.advance(delay - 1)
    await settle()
    const before = reads
    clock.advance(1)
    await settle()
    expect(reads).toBe(before + 1)
  }

  offline = false
  clock.advance(59_999)
  await settle()
  expect(reads).toBe(6)
  clock.advance(1)
  await settle()
  expect(reads).toBe(7)
  expect(page.snapshot().available).toBe(true)

  clock.advance(RELEASE_IDLE_MS - 1)
  await settle()
  expect(reads).toBe(7)
  clock.advance(1)
  await settle()
  expect(reads).toBe(8)
  stop()
})

it('reserves the rail slot only for a fresh unexpired available update', () => {
  const wall = Date.parse('2099-12-15T00:00:00Z')
  expect(railUpdateEntry({ available: true, view: availableView }, wall))
    .toEqual({ version: '1.2.0', label: '可更新至 v1.2.0' })
  expect(railUpdateEntry({ available: true, view: availableView }, Date.parse(availableView.valid_until!))).toBeNull()
  expect(railUpdateEntry({ available: false, view: availableView }, wall)).toBeNull()
  expect(railUpdateEntry({ available: true, view: null }, wall)).toBeNull()
  expect(railUpdateEntry({ available: true, view: { ...availableView, state: 'current' } }, wall)).toBeNull()
  expect(railUpdateEntry({ available: true, view: { ...availableView, state: 'blocked' } }, wall)).toBeNull()
  expect(railUpdateEntry({
    available: true, view: { ...availableView, state: 'unchecked', target: null, valid_until: null },
  }, wall)).toBeNull()
  for (const phase of ['submitting', 'download', 'verify', 'drain', 'restart', 'validate', 'uncertain'] as const) {
    expect(railUpdateEntry({
      available: true, view: { ...availableView, operation: makeOperation(phase) },
    }, wall)).toBeNull()
  }
  expect(railUpdateEntry({
    available: true, view: { ...availableView, operation: makeOperation('failed') },
  }, wall)).toEqual({ version: '1.2.0', label: '可更新至 v1.2.0' })
})

it('keeps download progress and rollback feedback intact', () => {
  expect(updateFeedback(makeOperation('download'), true, oldBuild, oldBuild, oldBuild))
    .toEqual({ text: '下载中', reload: false })
  expect(updateFeedback(
    makeOperation('rolled_back', { reason: 'handoff_or_candidate_not_ready' }),
    true, oldBuild, oldBuild, oldBuild,
  )).toEqual({ text: '更新未成功，旧版本已恢复。新版本未能安全接管。', reload: false })
  expect(updateFeedback(makeOperation('rolled_back'), true, oldBuild, newBuild, oldBuild).reload).toBe(true)
})

it('keeps the rail icon conditional while an open update dialog stays mounted', () => {
  const source = readFileSync(new URL('../src/features/settings/ReleaseUpdate.tsx', import.meta.url), 'utf8')
  const css = readFileSync(new URL('../src/features/settings/release-status.css', import.meta.url), 'utf8')
  const scheduler = readFileSync(new URL('../src/features/settings/releasePage.ts', import.meta.url), 'utf8')
  expect(source).toContain('const releaseScheduler = createReleaseScheduler(releasePage)')
  expect(source).not.toContain('window.setTimeout(tick')
  expect(source).not.toContain('window.setInterval')
  expect(source).toContain('railUpdateEntry(snapshot)')
  expect(source).toContain('showRailIcon && railEntry')
  expect(source).toContain('data-rail-update')
  expect(source).toContain('railEntry.label')
  expect(source).toContain('aria-label={railEntry.label}')
  expect(source).toContain('title={railEntry.label}')
  expect(source.match(/<RailDownloadStatus/g)).toHaveLength(1)
  expect(source).toContain('showRailIcon = railReady && !!railEntry && !down')
  expect(source).not.toContain('if (!settings && view.state !==')
  const icon = source.indexOf('{showRailIcon && railEntry &&')
  const dialog = source.indexOf('<dialog ref={dialog}')
  expect(icon).toBeGreaterThan(-1)
  expect(dialog).toBeGreaterThan(icon)
  expect(source.slice(icon, dialog)).not.toContain('return null')
  expect(source).toContain("document.querySelector<HTMLElement>('.mc-rail [data-rail-settings]')")
  expect(source).toContain('trigger.current ?? fallback')
  expect(source).toContain('pivot-update-trigger is-settings')
  expect(css).not.toContain('.mc-rail__footer > .pivot-update-trigger')
  expect(css).not.toContain('top: -31px')
  expect(css).not.toContain('data-download')
  expect(css).toContain('.mc-rail__footer > button[data-rail-update]')
  expect(scheduler).toContain('RELEASE_ACTIVE_MS = 1_400')
  expect(scheduler).toContain('RELEASE_IDLE_MS = 7_000')
  expect(scheduler).toContain('RELEASE_MAX_BACKOFF_MS = 60_000')
  expect(scheduler).toContain('page.expireProof()')
  expect(scheduler).toContain('page.read()')
  expect(scheduler).not.toContain('page.action')
  expect(scheduler).not.toContain('/user/cloud/release/')
})


it('keeps the download in the update slot and shows only a verified percentage', () => {
  const indeterminate = renderToStaticMarkup(<RailDownloadStatus ratio={null} />)
  expect(indeterminate).toContain('role="progressbar"')
  expect(indeterminate).toContain('aria-label="下载中"')
  expect(indeterminate).not.toContain('aria-valuenow')
  expect(indeterminate).not.toContain('%')
  for (const [ratio, percent] of [[0, 0], [.54, 54], [.999, 99], [1, 100]] as const) {
    const result = renderToStaticMarkup(<RailDownloadStatus ratio={ratio} />)
    expect(result).toContain(`aria-valuenow="${percent}"`)
    expect(result).toContain(`>${percent}%<`)
    expect(result).not.toContain('<button')
  }
})
