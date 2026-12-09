/**
 * Step 0 rework · right-drawer plain-text send.
 *
 * Root cause (Verifier, /workspace/pivot-review/step0-gate-smoke-2026-12-09/VERIFY.md):
 * the vendored stub `hasReplyIntent` returned `false` unconditionally, so CommentInput's
 * `normalize` produced "" and `useComposerSubmit` bailed before calling `onSubmit`.
 *
 * These checks pin the stub to the upstream Multica semantics
 * (/workspace/multica/packages/core/drafts/reply-annotation.ts) and drive the real
 * donor CommentInput through the drawer's own submit adapter.
 */
import { describe, expect, it, vi } from 'vitest'
import { el, fire, mount, type } from './interactionHarness'
import type { MessageSubmissionDto } from '../src/contracts/api'
import { hasReplyIntent, composeAnnotatedReply } from '../src/vendor/multica/stubs/core/drafts/reply-annotation'
import { useCommentDraftStore } from '../src/vendor/multica/stubs/core/issues/stores'

const { CommentInput } = await import('../src/vendor/multica/product/comment-input')
const { GlobalSuperAgentDrawer } = await import('../src/features/mission/GlobalSuperAgentDrawer')
const { INITIAL_STATE } = await import('../src/lib/store')

const TEXT = '抽屉发送自测'
/** What CommentInput's `normalize` does for a draft with no annotations (comment-input.tsx:189-192). */
const normalize = (raw: string) => (hasReplyIntent(raw, []) ? composeAnnotatedReply(raw, []) : '')

describe('reply-annotation stub · upstream hasReplyIntent semantics', () => {
  it('plain non-empty text has reply intent; whitespace-only text does not', () => {
    expect(hasReplyIntent(TEXT, [])).toBe(true)
    expect(hasReplyIntent('  前面有空格  ', [])).toBe(true)
    expect(hasReplyIntent('', [])).toBe(false)
    expect(hasReplyIntent('   ', [])).toBe(false)
    expect(hasReplyIntent('\n\t ', [])).toBe(false)
  })

  it('an annotation note alone also has reply intent (quote without note does not)', () => {
    expect(hasReplyIntent('', [{ note: '请修改' }])).toBe(true)
    expect(hasReplyIntent('  ', [{ note: ' ' }])).toBe(false)
    expect(hasReplyIntent('Overall', [{ note: '' }])).toBe(true)
  })

  it('normalize returns the text for plain drafts and "" for blank ones', () => {
    expect(normalize(TEXT)).toBe(TEXT)
    expect(normalize('  前后空白  ')).toBe('前后空白')
    expect(normalize('')).toBe('')
    expect(normalize('   ')).toBe('')
    // The guard `useComposerSubmit` applies (`if (!content || !content.trim()) return false`).
    expect(!!normalize(TEXT) && !!normalize(TEXT).trim()).toBe(true)
    expect(!!normalize('   ') && !!normalize('   ').trim()).toBe(false)
  })
})

describe('donor CommentInput · 发送 calls onSubmit with the plain text', () => {
  it('types into the composer textarea and the send button submits that text', async () => {
    const onSubmit = vi.fn(async (_content: string) => 'msg_1')
    const { host } = await mount(el(CommentInput, { issueId: 'step0-send', onSubmit }))
    const area = host.querySelector('[data-mc="comment-composer-input"]')!
    await type(area, TEXT)
    const send = host.querySelector('button[aria-label="发送"]')!
    expect(send.disabled).toBe(false)
    await fire(send, 'click')
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit.mock.calls[0]?.[0]).toBe(TEXT)
  })

  it('whitespace-only text keeps 发送 disabled and never calls onSubmit', async () => {
    const onSubmit = vi.fn(async () => 'msg_1')
    const { host } = await mount(el(CommentInput, { issueId: 'step0-blank', onSubmit }))
    const area = host.querySelector('[data-mc="comment-composer-input"]')!
    await type(area, '   ')
    const send = host.querySelector('button[aria-label="发送"]')!
    expect(send.disabled).toBe(true)
    await fire(send, 'click')
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

describe('right drawer · submit adapter reaches onSend with task_ref null', () => {
  it('a plain sentence in the drawer composer produces one submission carrying that text', async () => {
    const onSend = vi.fn(async (_submission: MessageSubmissionDto) => undefined)
    const { host } = await mount(el(GlobalSuperAgentDrawer, {
      state: INITIAL_STATE, onSend, onClose: () => undefined,
    }))
    const area = host.querySelector('[data-mc="comment-composer-input"]')!
    await type(area, TEXT)
    const send = host.querySelector('button[aria-label="发送"]')!
    await fire(send, 'click')
    expect(onSend).toHaveBeenCalledTimes(1)
    const submission = onSend.mock.calls[0]?.[0] as MessageSubmissionDto
    expect(submission.text).toBe(TEXT)
    expect(submission.task_ref).toBeNull()
    expect(submission.attachments).toEqual([])
    expect(submission.client_message_id).toMatch(/^sa62-/)
  })

  it('leaves the shared draft store free of the test drafts', () => {
    // The draft store is module-level in the stub; keep later tests clean.
    useCommentDraftStore.getState().clearDraft('new:step0-send')
    useCommentDraftStore.getState().clearDraft('new:step0-blank')
    expect(useCommentDraftStore.getState().getAnnotations('new:step0-send')).toEqual([])
  })
})
