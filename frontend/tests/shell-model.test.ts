import { describe, expect, it } from 'vitest'
import { getConnectionLabel, getConnectionState, getShellViewMeta, searchShortcutLabel } from '../src/features/shell/shellModel'
import type { ScreenEntry } from '../src/registry/screens'

describe('product shell model', () => {
  it('keeps the top-level views in one shared information hierarchy', () => {
    expect(getShellViewMeta('board')).toMatchObject({ label: '工作区', kind: 'workspace' })
    expect(getShellViewMeta('daily')).toMatchObject({ label: '对话', kind: 'conversation' })
    expect(getShellViewMeta('settings')).toMatchObject({ label: '设置', kind: 'settings' })
    expect(getShellViewMeta('screen:plugins')).toMatchObject({ label: '插件', kind: 'screen' })
  })

  it('reads dynamic screen labels from the view registry', () => {
    const screens = [{ id: 'reports', title: '报告中心' }, { id: 'examples', title: ' 示例页 ' }] as unknown as readonly ScreenEntry[]
    expect(getShellViewMeta('screen:reports', screens)).toMatchObject({ label: '报告中心', kind: 'screen' })
    expect(getShellViewMeta('screen:examples', screens).label).toBe('示例页')
    expect(getShellViewMeta('screen:unknown', screens).label).toBe('unknown')
    expect(getShellViewMeta('screen:unknown', screens).description).toContain('工作区页面')
  })

  it('maps transport state to one stable shell status vocabulary', () => {
    expect(getConnectionState(false, true, false)).toBe('loading')
    expect(getConnectionState(false, false, false)).toBe('offline')
    expect(getConnectionState(true, false, true)).toBe('resyncing')
    expect(getConnectionState(true, false, false)).toBe('ready')
    expect(getConnectionLabel('offline')).toContain('断开')
    expect(getConnectionLabel('ready')).toContain('已连接')
  })

  it('shows a platform-appropriate global search shortcut hint', () => {
    expect(searchShortcutLabel('MacIntel')).toBe('⌘K')
    expect(searchShortcutLabel('Win32')).toBe('Ctrl K')
  })
})
