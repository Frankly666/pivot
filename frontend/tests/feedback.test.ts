import { describe, expect, it, vi } from 'vitest'
import { views } from '../src/registry/plugins'
import { clipboardImages, randomId, validate } from '../src/plugins/feedback/input'
import { feedbackReasonLabel, feedbackReasonLabels } from '../src/contracts/feedback'
import { KernelTransport } from '../src/lib/transport'

const png = new File(['image'], 'shot.png', { type: 'image/png' })

describe('feedback', () => {
  it('registers a separate rail action', () => {
    expect(views.rail.find(x => x.id === 'feedback')?.title).toEqual('反馈问题与建议')
  })

  it('reads files once, falls back to clipboard items, and leaves text pastes alone', () => {
    const item = { type: png.type, getAsFile: () => png }
    const paste = (files: File[], items: unknown[]) => clipboardImages({ files, items } as unknown as DataTransfer)
    expect(paste([png], [item])).toEqual([png])
    expect(paste([], [item, item])).toEqual([png, png])
    expect(paste([], [{ type: 'text/plain' }])).toEqual([])
  })

  it('checks count, MIME, individual and aggregate limits', () => {
    const big = { type: png.type, size: 7 * 1024 ** 2 } as File
    expect(validate([png, png])).toBe('')
    expect(validate([new File(['x'], 'x.svg', { type: 'image/svg+xml' })])).toContain('PNG')
    expect(validate(Array(7).fill(png))).toContain('6')
    expect(validate([big, big])).toContain('12')
    expect(validate([{ type: png.type, size: 9 * 1024 ** 2 } as File])).toContain('8')
  })

  it('sends only the explicit payload with no device id in the URL', async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ id: 'ok' }) })
    vi.stubGlobal('fetch', fetch)
    try {
      const device = randomId()
      const body = { command: randomId(), images: ['abc'], description: '描述' }
      expect(device).toMatch(/^[a-f0-9]{8}-.{4}-4.{3}-[89ab].{3}-.{12}$/)
      expect(device).not.toBe(body.command)
      await new KernelTransport('/pivot2/api/v1').submitFeedback(device, body)
      const [path, options] = fetch.mock.calls[0]
      expect(path).toBe('/pivot2/api/v1/user/feedback')
      expect(options.headers['X-Feedback-Device']).toBe(device)
      expect(JSON.parse(options.body)).toEqual(body)
    } finally { vi.unstubAllGlobals() }
  })

  it('maps safe reason codes to fixed Chinese labels without echoing raw errors', () => {
    expect(feedbackReasonLabels).toEqual({
      analysis_fallback: '模型整理未完成，仅据原文与图数待核实',
      github_auth: 'GitHub 未登录或授权失效，发布已暂停',
      github_repo: 'GitHub 仓库不可用，发布已暂停',
      github_rate_limit: 'GitHub 接口限流，稍后自动重试',
      github_timeout: 'GitHub 请求超时，稍后自动重试',
      github_unknown: 'GitHub 发布暂时失败，稍后自动重试',
      reconcile_pending: '发布结果待核对，不会重复发布',
    })
    for (const [code, text] of Object.entries(feedbackReasonLabels)) {
      expect(feedbackReasonLabel(code)).toBe(text)
    }
    expect(feedbackReasonLabel('stderr token=private-test')).toBe('')
    expect(feedbackReasonLabel(null)).toBe('')
  })
})
