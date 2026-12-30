import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { document, fireDocument, mount } from './interactionHarness'
import { CraftSkeleton } from '../src/ui/CraftSkeleton'
import { CraftPopconfirm } from '../src/ui/CraftPopconfirm'
import { CraftFoilCard } from '../src/ui/CraftFoilCard'
import { MarketplaceCover } from '../src/plugins/capabilities/MarketplaceCover'

afterEach(() => vi.useRealTimers())

describe('Track B craft waiting and cards', () => {
  it('delays skeletons for 300ms and holds them for 500ms', async () => {
    const rendered = await mount(<CraftSkeleton loading variant="rows" count={2} />, { settle: false })
    expect(rendered.host.querySelector('.craft-skeleton')).toBeNull()
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 180)) })
    expect(rendered.host.querySelector('.craft-skeleton')).toBeNull()
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 140)) })
    expect(rendered.host.querySelector('.craft-skeleton')).toBeTruthy()
    await rendered.rerender(<CraftSkeleton loading={false} variant="rows" count={2} />)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 400)) })
    expect(rendered.host.querySelector('.craft-skeleton')).toBeTruthy()
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 125)) })
    expect(rendered.host.querySelector('.craft-skeleton')).toBeNull()
    rendered.unmount()
  })

  it('opens, cancels, confirms and dismisses CraftPopconfirm with Escape', async () => {
    const onConfirm = vi.fn()
    const { host, unmount } = await mount(<CraftPopconfirm trigger={<button type="button">卸载</button>}
      title="确认卸载" onConfirm={onConfirm} />)
    const trigger = host.querySelector('button')!
    await act(async () => { trigger.dispatch('click') })
    const dialog = document.body.querySelector('[role="dialog"]')!
    expect(dialog.textContent).toContain('确认卸载')
    await fireDocument('keydown', dialog, { key: 'Escape' })
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    await act(async () => { trigger.dispatch('click') })
    const reopened = document.body.querySelector('[role="dialog"]')!
    await act(async () => { reopened.querySelector('button')!.dispatch('click') })
    await act(async () => { trigger.dispatch('click') })
    const confirmed = document.body.querySelector('[role="dialog"]')!
    const buttons = confirmed.querySelectorAll('button')
    await act(async () => { buttons[1].dispatch('click') })
    expect(onConfirm).toHaveBeenCalledTimes(1)
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    unmount()
  })

  it('switches foil presets and flips the credential card while shipping reduced-motion rules', async () => {
    const { host, unmount } = await mount(<CraftFoilCard name="整理笔记" hash="abc123" publisher="Team" version="1.2.0" accessTier="readonly" />)
    const presets = host.querySelectorAll('button')
    await act(async () => { presets[2].dispatch('click') })
    expect(host.querySelector('.craft-foil-card')?.getAttribute('data-preset')).toBe('prism')
    await act(async () => { host.querySelector('.craft-foil-card')!.dispatch('click') })
    expect(host.querySelector('.craft-foil-card')?.getAttribute('data-flipped')).toBe('true')
    expect(host.textContent).toContain('SHA-256')
    const css = fs.readFileSync(path.resolve(process.cwd(), 'src/ui/craft-foil-card.css'), 'utf8')
    expect(css).toContain("@media (prefers-reduced-motion: reduce)")
    expect(css).toContain(":root[data-reduced-motion='true']")
    unmount()
  })

  it('renders book-fold pages only for Skill or document covers', () => {
    const skill = renderToStaticMarkup(<MarketplaceCover item={{ kind: 'skill', name: 'Skill', slug: 'skill' }} />)
    const plugin = renderToStaticMarkup(<MarketplaceCover item={{ kind: 'plugin', name: 'Plugin', slug: 'plugin', category: 'coding' }} />)
    const doc = renderToStaticMarkup(<MarketplaceCover item={{ kind: 'plugin', name: 'Docs', slug: 'docs', category: 'office' }} />)
    expect(skill).toContain('data-book-fold="true"')
    expect(skill.match(/data-page=/g)).toHaveLength(3)
    expect(plugin).not.toContain('data-book-fold="true"')
    expect(doc).toContain('data-book-fold="true"')
  })
})
