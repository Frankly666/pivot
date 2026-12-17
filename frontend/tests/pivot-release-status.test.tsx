import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { ReleaseStatusPanel, type ReleasePreview } from '../src/features/settings/ReleaseStatus'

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
  expect(html).toContain('界面')
  expect(html).toContain('查看详情')
  expect(html).toContain('检查于')
  expect(html).toContain('尚未验证运行兼容性')
  expect(html).not.toContain('更新并重启')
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
