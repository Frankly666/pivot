import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QuickDispatch } from '../src/features/mission/QuickDispatch'

const render = (connected: boolean, initialLoading = false) => renderToStaticMarkup(
  <QuickDispatch connected={connected} initialLoading={initialLoading}
    send={async () => undefined} onSent={() => undefined} />,
)

describe('quick dispatch first snapshot status', () => {
  it('distinguishes an active initial read from a confirmed disconnect and from ready', () => {
    expect(render(false, true)).toContain('正在读取…')
    expect(render(false, true)).not.toContain('等待重新连接')
    expect(render(false)).toContain('等待重新连接')
    expect(render(true)).not.toContain('quick-dispatch__status')
    expect(render(true)).not.toContain('等待重新连接')
  })
})
