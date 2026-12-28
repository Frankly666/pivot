import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { AppRail, PageHeader } from '../src/features/shell/MulticaChrome'
import { countMissionBuckets } from '../src/lib/missionCounts'
import { RailActions } from '../src/registry/RailActions'
import { views } from '../src/registry/plugins'

const header = {
  title: '进行中', counts: countMissionBuckets([]), connected: true, paused: false,
  onlineWorkers: 1, workerTotal: 1, onOpenSearch: () => undefined,
}

describe('Responsive navigation', () => {
  it('leaves desktop navigation and actions to the visible sidebar', () => {
    const html = renderToStaticMarkup(<PageHeader {...header} viewPickerAvailable={false} sidebarVisible />)
    expect(html).toContain('<div class="mc-page-header__title"><span>进行中</span></div>')
    expect(html).not.toContain('筛选任务')
    for (const label of ['工作选项', '搜索任务', '快捷派活']) expect(html).not.toContain(`aria-label="${label}"`)
  })
  it('keeps a single view switcher in the header when the sidebar is unavailable', () => {
    const html = renderToStaticMarkup(<PageHeader {...header} viewPickerAvailable />)
    expect(html.match(/title="筛选任务"/g)).toHaveLength(1)
    expect(html).not.toContain('board-filter')
    for (const label of ['工作选项', '搜索任务']) expect(html).toContain(`aria-label="${label}"`)
    expect(html).not.toContain('aria-label="快捷派活"')
    const project = renderToStaticMarkup(<PageHeader {...header} title="example/project" sidebarVisible viewPickerAvailable />)
    expect(project).toContain('title="筛选任务"')
    expect(project).not.toContain('data-work-search')
  })
  it('keeps desktop destinations and dynamic workspace entries directly accessible', () => {
    const screens = [...views.screens, { ...views.screens.find(item => item.id === 'plugins')!, id: 'example', title: '示例' }]
    const html = renderToStaticMarkup(<AppRail workspaceScreens={screens} mainView="screen:example" />)
    for (const id of ['work', 'chat', 'plugins', 'example']) expect(html).toContain(`data-space="${id}"`)
    expect(html).toContain('data-rail-magpie')
    expect(html).toContain('data-action-id="feedback"')
    expect(html).not.toContain('data-rail-more')
    expect(html.match(/aria-current="page"/g)).toHaveLength(1)
  })
  it('only adds the timer to desktop spaces, preserving the original three footer actions', () => {
    for (const hidden of [true, false]) {
      const screens = views.screens.filter(screen => !(hidden && screen.id === 'schedules'))
      const html = renderToStaticMarkup(<AppRail workspaceScreens={screens} />)
      const [primary, footer] = html.split('<div class="mc-rail__footer">')
      expect(primary).not.toContain('data-rail-magpie')
      expect(primary!.includes('data-space="schedules"')).toBe(!hidden)
      expect([...footer!.matchAll(/data-rail-id="([^"]+)"/g)].map(match => match[1]))
        .toEqual(['magpie', 'action:feedback', 'settings'])
      expect(footer).toContain('class="mc-rail__icon mc-rail__action"')
      expect(footer).not.toContain('mc-rail__space-label')
    }
  })
  it('routes a single scheduled alert to its visible slot without changing the accessible name', () => {
    const plugin = views.screens.find(item => item.id === 'plugins')!
    const timer = { ...plugin, id: 'schedules', title: '定时任务' }
    const render = (mobile: boolean, count: number, screens = [plugin, timer]) => renderToStaticMarkup(
      <RailActions mobile={mobile} mainView="board" screens={screens} schedulesUnread={count}
        spaces={['work', 'chat'].map(id => ({ id, label: id, title: id, attrs: {}, glyph: null, open: () => undefined }))} />)
    for (const mobile of [true, false]) {
      const html = render(mobile, 3)
      const trigger = html.match(/<button[^>]*data-schedules-unread[^>]*>/g)
      expect(trigger).toHaveLength(1)
      expect(trigger![0]).toContain(mobile ? 'aria-label="更多"' : 'aria-label="定时任务"')
      expect(trigger![0]).toContain('aria-describedby=')
      expect(html).toContain('定时任务有 3 条未读提醒')
      expect(render(mobile, 0)).not.toContain('data-schedules-unread')
      expect(render(mobile, 3, [plugin])).not.toContain('data-schedules-unread')
    }
  })
  it('marks the More slot only for destinations in its menu', () => {
    const screens = [...views.screens, { ...views.screens.find(item => item.id === 'plugins')!, id: 'example', title: '示例' }]
    for (const mainView of ['settings', 'screen:example', 'screen:plugins', 'magpie', 'board', 'daily'] as const) {
      const html = renderToStaticMarkup(<RailActions mobile mainView={mainView} screens={screens}
        spaces={['work', 'chat'].map(id => ({ id, label: id, title: id, attrs: {}, glyph: null, open: () => undefined }))} />)
      expect(html).toContain('data-rail-more')
      expect(html).not.toContain('data-action-id="feedback"')
      expect(html.match(/aria-current="page"/g)).toHaveLength(1)
      expect(/<button[^>]*data-rail-more[^>]*aria-current="page"/.test(html)).toBe(['settings', 'screen:example', 'screen:plugins', 'magpie'].includes(mainView))
    }
  })
})
