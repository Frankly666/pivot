import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  acceptReleaseView, createReleasePage, offlineRelease, parseReleaseView, releaseRequestFence, reserveReleaseReload, updateFeedback,
} from '../src/features/settings/releaseUpdateFeedback.ts'

const old = 'a'.repeat(40)
const next = 'b'.repeat(40)
const third = 'c'.repeat(40)
const id = 'synthetic_operation_01'
const release = (build_id, version = '1.1.0') => ({ build_id, version })
const operation = (phase, patch = {}) => ({
  operation_id: id, revision: 5, phase, current_build: old, target_build: next,
  received_bytes: null, signed_total_bytes: null, reason: null, ...patch,
})
const basic = {
  managed: true, state: 'available', current: release(old, '1.0.0'), target: release(next),
  valid_until: '2026-12-15T00:10:00Z', operation: null, findings: [],
  notes: { features: ['新的版本说明'], improvements: [], fixes: [] }, confirmation: null,
}
const nonce = { nonce: 'synthetic_confirmation_a', build: next, until: basic.valid_until }
const initial = { view: null, available: false, confirmation: null }

test('valid owner views retain grouped notes and reject malformed status or unknown policy data', () => {
  assert.deepEqual(parseReleaseView(basic), basic)
  assert.ok(parseReleaseView({ ...basic, operation: operation('installed') }))
  assert.ok(parseReleaseView({ ...basic, state: 'blocked', findings: [{ code: 'migration_required', plugin: null }] }))
  for (const invalid of [
    null, {}, { ...basic, managed: false }, { ...basic, current: release(834) },
    { ...basic, target: null }, { ...basic, valid_until: 'n/a' },
    { ...basic, state: 'blocked', confirmation: nonce.nonce },
    { ...basic, findings: [{ code: 'migration_required', plugin: null }] },
    { ...basic, state: 'blocked', findings: [{ code: 'new_policy_code', plugin: null }] },
    { ...basic, notes: { features: [{ html: 'not text' }], improvements: [], fixes: [] } },
    { ...basic, operation: operation('brand-new-status') },
    { ...basic, operation: operation('installed', { reason: {} }) },
    { ...basic, operation: operation('installed', { target_build: 'old-snapshot' }) },
    { ...basic, operation: operation('install', { operation_id: 'short', revision: 0 }) },
  ]) assert.equal(parseReleaseView(invalid), null)
})

test('installed requires current owner evidence, this target, the compiled entry and the document marker', () => {
  const installed = operation('installed')
  assert.deepEqual(updateFeedback(installed, false, next, next, next), { text: null, reload: false })
  assert.deepEqual(updateFeedback(installed, true, next, next, next), { text: '新版本已就绪', reload: false })
  for (const [api, entry, marker, reload] of [
    [old, old, old, false], [third, old, old, false], [next, old, old, true],
    [next, next, old, false], [next, undefined, next, false],
    [undefined, next, next, false], [null, old, old, false],
  ]) {
    const result = updateFeedback(installed, true, api, entry, marker)
    assert.match(result.text, /仍在核对网页与服务版本/)
    assert.equal(result.reload, reload)
  }
})

test('rollback names recovery only after proving the old build and does not reload for contradictory API', () => {
  const rolled = operation('rolled_back', { reason: 'handoff_or_candidate_not_ready' })
  assert.deepEqual(updateFeedback(rolled, false, old, old, old), { text: null, reload: false })
  assert.match(updateFeedback(rolled, true, old, old, old).text, /旧版本已恢复。新版本未能安全接管/)
  assert.deepEqual(updateFeedback(rolled, true, next, old, old).reload, false)
  assert.doesNotMatch(updateFeedback(rolled, true, next, next, next).text, /已恢复/)
  assert.equal(updateFeedback(rolled, true, old, next, next).reload, true)
})

test('failure, cancellation and uncertainty are distinct and raw reasons are never reflected', () => {
  assert.match(updateFeedback(operation('failed', { reason: 'release_verification_failed' }), true).text, /验签未通过/)
  assert.equal(updateFeedback(operation('failed', { reason: '__proto__' }), true).text, '更新未完成，未切换版本')
  assert.equal(updateFeedback(operation('cancelled'), true).text, '更新已取消，未切换版本')
  assert.match(updateFeedback(operation('uncertain', { reason: 'activation_unconfirmed' }), true).text, /未能确认.*不要重复提交/)
  assert.doesNotMatch(updateFeedback(operation('uncertain', { reason: 'private exception line' }), true).text, /private/)
  assert.doesNotMatch(updateFeedback(operation('uncertain'), true, next, next, next).text, /未切换|已恢复|已就绪/)
})

test('only the current generation can resolve an owner action or apply a status reply', () => {
  const fence = releaseRequestFence()
  const delayed = fence.read()
  const checking = fence.action()
  assert.equal(fence.current(delayed), false) // Late status success and failure use the same guard.
  assert.equal(fence.read(), null)
  assert.equal(fence.action(), null)
  assert.equal(fence.current(checking), true)
  assert.equal(fence.finish(checking), true)
  const poll = fence.read()
  assert.equal(fence.current(checking), false)
  const pending = fence.action()
  assert.equal(fence.current(poll), false)
  fence.invalidate()
  const fresh = fence.action()
  assert.equal(fence.current(pending), false)
  assert.equal(fence.finish(pending), false)
  assert.equal(fence.read(), null)
  assert.equal(fence.finish(fresh), true)
  assert.ok(fence.read())
})

test('stale revisions or conflicting immutable fields never restore disconnected authority', () => {
  const completed = { ...basic, state: 'unchecked', current: release(next), target: null,
    operation: operation('installed', { revision: 9 }) }
  const online = acceptReleaseView(initial, completed)
  const offline = offlineRelease(online)
  const invalid = [
    operation('validate', { revision: 8 }),
    operation('validate', { revision: 9 }),
    operation('installed', { current_build: third, revision: 10 }),
    operation('installed', { target_build: third, revision: 10 }),
  ]
  for (const op of invalid) {
    const restored = acceptReleaseView(offline, { ...completed, operation: op }, nonce)
    assert.deepEqual(restored, offline)
    assert.equal(updateFeedback(restored.view.operation, restored.available, next, next, next).text, null)
  }
  assert.equal(acceptReleaseView(offline, completed).available, true)
})

test('disconnect and changed candidate or operation revoke the existing confirmation', () => {
  const accepted = acceptReleaseView(initial, basic, nonce)
  assert.equal(accepted.confirmation, nonce)
  assert.equal(acceptReleaseView(accepted, basic).confirmation, nonce)
  assert.equal(offlineRelease(accepted).confirmation, null)
  assert.equal(acceptReleaseView(offlineRelease(accepted), basic).confirmation, null)
  assert.equal(acceptReleaseView(accepted, { ...basic, target: release(third) }).confirmation, null)
  assert.equal(acceptReleaseView(accepted, { ...basic, valid_until: '2026-12-16T00:00:00Z' }).confirmation, null)
  assert.equal(acceptReleaseView(accepted, { ...basic, operation: operation('uncertain') }).confirmation, null)
})

test('one same-page reload per operation in a tab, without unsafe fallback when storage fails', () => {
  const entries = new Map()
  const session = { getItem: key => entries.get(key) ?? null, setItem: (key, value) => entries.set(key, value) }
  assert.equal(reserveReleaseReload(session, id), true)
  assert.equal(reserveReleaseReload(session, id), false)
  assert.equal(reserveReleaseReload(session, 'synthetic_operation_02'), true)
  assert.equal(reserveReleaseReload(session, 'short'), false)
  assert.equal(reserveReleaseReload({ getItem: () => null, setItem: () => { throw new Error('blocked') } }, id), false)
  assert.equal(reserveReleaseReload({ getItem: () => null, setItem: () => {} }, id), false)
})


function fakeTimers() {
  let now = 0
  let nextId = 0
  const items = new Map()
  return {
    now: () => now,
    set: (fire, delay) => { const timer = ++nextId; items.set(timer, { at: now + delay, fire }); return timer },
    clear: timer => { items.delete(timer) },
    advance(ms) {
      const end = now + ms
      while (true) {
        const item = [...items].filter(([, event]) => event.at <= end).sort((a, b) => a[1].at - b[1].at)[0]
        if (!item) break
        const [timer, { at, fire }] = item
        items.delete(timer)
        now = at
        fire()
      }
      now = end
    },
  }
}

test('a never-returning GET times out, revokes both page views, and releases the next read', async () => {
  const timers = fakeTimers()
  const installed = { ...basic, state: 'unchecked', target: null, current: release(next), operation: operation('installed') }
  let count = 0
  let stalled
  const page = createReleasePage(signal => {
    ++count
    if (count !== 2) return Promise.resolve(installed)
    stalled = signal
    return new Promise(() => {})
  }, timers, timers.now)
  const views = [[], []]
  const subscriptions = views.map(values => page.subscribe(() => values.push(page.snapshot().available)))
  await page.read()
  assert.deepEqual(views, [[true], [true]])
  const delayed = page.read()
  await Promise.resolve()
  await page.read() // Another mount must not start a competing poll.
  assert.equal(count, 2)
  timers.advance(4000)
  await delayed
  assert.equal(stalled.aborted, true)
  assert.deepEqual(views, [[true, false], [true, false]])
  assert.equal(updateFeedback(page.snapshot().view.operation, page.snapshot().available, next, next, next).text, null)
  await page.read()
  assert.equal(count, 3)
  assert.deepEqual(views, [[true, false, true], [true, false, true]])
  subscriptions.forEach(dispose => dispose())
})

test('owner POST deadlines release the shared action and follow with one GET, without re-sending POST', async () => {
  const timers = fakeTimers()
  let reads = 0
  let posts = 0
  let pending
  let latePostResponse
  const page = createReleasePage(() => { ++reads; return Promise.resolve(basic) }, timers, timers.now)
  await page.read()
  const stalled = page.action(signal => {
    ++posts
    pending = signal
    return new Promise(resolve => { latePostResponse = resolve })
  }, '先查看真实状态', 'rail')
  await Promise.resolve()
  await page.read()
  await page.action(() => { ++posts; return Promise.resolve(basic) }, '另一个组件', 'settings')
  assert.equal(reads, 1)
  assert.equal(posts, 1)
  assert.equal(page.snapshot().checking, true)
  assert.equal(page.snapshot().available, false)
  timers.advance(7000)
  await stalled
  assert.equal(pending.aborted, true)
  assert.equal(page.snapshot().checking, false)
  assert.equal(page.snapshot().notice, '先查看真实状态')
  for (let i = 0; i < 6; i++) await Promise.resolve()
  assert.equal(reads, 2)
  assert.equal(posts, 1)
  assert.equal(page.snapshot().available, true)
  assert.equal(page.snapshot().notice, '')
  latePostResponse({ ...basic, operation: operation('installed'), current: release(next) })
  for (let i = 0; i < 4; i++) await Promise.resolve()
  assert.equal(page.snapshot().view, basic)
})

test('proof expires independently without any GET completion and late pre-action GET cannot restore it', async () => {
  const timers = fakeTimers()
  const installed = { ...basic, state: 'unchecked', target: null, current: release(next), operation: operation('installed') }
  let resolveRead
  let reads = 0
  const page = createReleasePage(() => {
    return ++reads === 1 ? Promise.resolve(installed) : new Promise(resolve => { resolveRead = resolve })
  }, timers, timers.now)
  await page.read()
  timers.advance(11_000)
  const getsStuck = page.read()
  await Promise.resolve()
  timers.advance(1000)
  assert.equal(page.snapshot().available, false)
  const post = page.action(() => Promise.resolve(basic), '...', 'settings', () => nonce)
  await post
  resolveRead(installed)
  await getsStuck
  assert.equal(page.snapshot().view, basic)
  assert.equal(page.confirmation('rail', 1), null)
  assert.equal(page.confirmation('settings', 1), nonce)
  assert.equal(page.confirmation('settings', Date.parse(nonce.until)), null)
  page.close('rail')
  assert.equal(page.confirmation('settings', 1), nonce)
  page.close('settings')
  assert.equal(page.confirmation('settings', 1), null)
})

test('the final POST guard rereads wall-clock validity and only polls for expired proof', async () => {
  const timers = fakeTimers()
  let gets = 0
  let posts = 0
  let wall = Date.parse(nonce.until) - 10
  const page = createReleasePage(() => { ++gets; return Promise.resolve(basic) }, timers, timers.now, () => wall)
  await page.action(() => Promise.resolve(basic), '...', 'rail', () => nonce)
  assert.equal(page.confirmation('rail'), nonce)
  wall += 10
  await page.action(() => { ++posts; return Promise.resolve(basic) }, '...', 'rail', undefined, nonce.nonce)
  for (let i = 0; i < 6; i++) await Promise.resolve()
  assert.equal(posts, 0)
  assert.equal(gets, 1)
  wall -= 5
  await page.action(() => Promise.resolve(basic), '...', 'rail', () => nonce)
  await page.action(() => { ++posts; return Promise.resolve(basic) }, '...', 'rail', undefined, nonce.nonce)
  assert.equal(posts, 1)
  assert.equal(gets, 1)
})
