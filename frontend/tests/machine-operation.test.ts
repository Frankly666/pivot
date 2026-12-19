import { afterEach, describe, expect, it, vi } from 'vitest'
import { KernelTransport } from '../src/lib/transport'
import { renderToStaticMarkup } from 'react-dom/server'
import { createElement } from 'react'
import { MachineOperationPanel } from '../src/features/mission/MachineOperationPanel'

afterEach(() => vi.unstubAllGlobals())

describe('controlled machine operations', () => {
  it('posts the reviewed operation contract without shell fields', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: 'accepted', summary: '已接收' }), { status: 200 }))
    vi.stubGlobal('fetch', fetch)
    const transport = new KernelTransport('http://localhost/api')
    await transport.runMachineOperation({ operation: 'check-deploy', worker_id: 'worker-1', environment: 'staging', request_id: 'req-1', confirmed: true })
    expect(fetch).toHaveBeenCalledWith('http://localhost/api/user/operations', expect.objectContaining({ method: 'POST' }))
    const init = fetch.mock.calls[0]?.[1] as RequestInit
    expect(JSON.parse(String(init.body))).toEqual({ operation: 'check-deploy', worker_id: 'worker-1', environment: 'staging', request_id: 'req-1', confirmed: true })
    expect(String(init.body)).not.toContain('shell')
  })

  it('shows an unavailable state when no controlled executor is wired', () => {
    const html = renderToStaticMarkup(createElement(MachineOperationPanel, { context: { workers: [] }, onClose: () => {} }))
    expect(html).toContain('暂无可用工作机')
    expect(html).toContain('生成执行计划')
    expect(html).not.toContain('终端')
  })
})

