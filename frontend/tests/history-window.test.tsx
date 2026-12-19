import { createElement, useState } from 'react'
import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { EarlierRows, useHistoryWindow } from '../src/ui/HistoryWindow'
import { el, fire, mount } from './interactionHarness'

interface Row { id: string; text: string }

function Probe({ rows: initial }: { readonly rows: readonly Row[] }) {
  const [rows, setRows] = useState(initial)
  const history = useHistoryWindow(rows, { scope: 'probe', id: row => row.id, follow: true })
  return <div>
    <button type="button" data-append onClick={() => setRows([...rows, { id: `r${rows.length}`, text: `记录 ${rows.length}` }])}>追加</button>
    <EarlierRows history={history} noun="记录" />
    <ol data-window>{history.shown.map(row => <li key={row.id}>{row.text}</li>)}</ol>
  </div>
}

describe('history windows', () => {
  it('keeps the initial DOM bounded, pages older rows and follows a new tail', async () => {
    const rows = Array.from({ length: 80 }, (_, i) => ({ id: `r${i}`, text: `记录 ${i}` }))
    const { host, unmount } = await mount(el(Probe, { rows }))
    expect(host.querySelector('[data-window]')!.children).toHaveLength(32)
    expect(host.textContent).toContain('查看更早的 32 条记录')
    await fire(host.querySelector('[data-history-earlier]')!, 'click')
    expect(host.querySelector('[data-window]')!.children).toHaveLength(64)
    expect(host.textContent).toContain('记录 16')
    const before = host.querySelector('[data-window]')!.children[32]!.textContent
    await fire(host.querySelector('[data-append]')!, 'click')
    expect(host.querySelector('[data-window]')!.children).toHaveLength(65)
    expect(host.querySelector('[data-window]')!.children[32]!.textContent).toBe(before)
    await unmount()
  })

  it('does not mutate the source rows while paging', () => {
    const rows = [{ id: 'a', text: 'a' }, { id: 'b', text: 'b' }]
    function Static() {
      const history = useHistoryWindow(rows, { scope: 'static', id: row => row.id })
      return <>{history.shown.map(row => row.text)}</>
    }
    expect(renderToStaticMarkup(createElement(Static))).toContain('ab')
    expect(rows).toEqual([{ id: 'a', text: 'a' }, { id: 'b', text: 'b' }])
  })
})
