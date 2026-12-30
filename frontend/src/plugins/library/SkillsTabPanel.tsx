import { useEffect, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import type { CapabilityView } from '../../contracts/capabilities'
import { PageNotice } from '../shared/PluginPage'
import { CapabilityControls, matches, useInstalled, type InstalledProps } from '../capabilities/InstalledCapabilities'
import { MarketplaceCover } from '../capabilities/MarketplaceCover'
import { MarketplaceDialog } from '../capabilities/MarketplaceModals'
import { metadata, tiers } from '../capabilities/definitions'
import { CraftPopconfirm } from '../../ui/CraftPopconfirm'
import { pushStatusToast } from '../../ui/CraftToast'
import { triggerOptimisticShake } from '../../ui/waitingMotion'

function OptimisticControls({ entry, busy, write }: Pick<React.ComponentProps<typeof CapabilityControls>, 'entry' | 'busy' | 'write'>) {
  const [values, setValues] = useState({ enabled: entry.enabled, auto_attach: entry.auto_attach })
  useEffect(() => setValues({ enabled: entry.enabled, auto_attach: entry.auto_attach }), [entry.enabled, entry.auto_attach])
  async function toggle(field: 'enabled' | 'auto_attach') {
    const previous = values[field]
    const next = !previous
    setValues(current => ({ ...current, [field]: next }))
    const ok = await write(entry.slug, { method: 'PATCH', body: { [field]: next } })
    if (!ok) {
      setValues(current => ({ ...current, [field]: previous }))
      triggerOptimisticShake(document.querySelector<HTMLElement>(`[data-skill="${entry.slug}"]`))
      pushStatusToast('切换失败，可重试', 'danger')
    }
  }
  return <div className="caps"><div className="cap-toggles">
    {([['enabled', '启用'], ['auto_attach', '自动装配']] as const).map(([field, label]) => <span className="cap-toggle" key={field}>{label}
      <button type="button" role="switch" className="cap-switch" aria-label={entry.name + ' ' + label} aria-checked={values[field]} disabled={busy} onClick={() => void toggle(field)} />
    </span>)}
  </div></div>
}

function SkillEditor({ item, onClose, state }: {
  item: CapabilityView; onClose: () => void; state: ReturnType<typeof useInstalled>
}) {
  const [content, setContent] = useState(item.content ?? '')
  return <MarketplaceDialog title={'编辑 SKILL.md · ' + item.name} busy={state.busy} onClose={onClose}>
    <form className="mp-dialog__body" onSubmit={async e => {
      e.preventDefault()
      if (content.trim() && await state.write(item.slug, { method: 'PUT', body: { ...metadata(item), content } })) onClose()
    }}>
      {!item.content && <p className="mp-warning">服务只返回了摘要，请填写完整的 SKILL.md。保存后会替换原文。</p>}
      <textarea className="mp-input" aria-label="SKILL.md" rows={14} required disabled={state.busy}
        value={content} onChange={e => setContent(e.target.value)} />
      {state.error && <p className="mp-error" role="alert">{state.error}</p>}
      <button type="submit" className="p2p-btn p2p-btn--primary" disabled={state.busy || !content.trim() || content === item.content}>保存并替换</button>
    </form>
  </MarketplaceDialog>
}

export function SkillsTabPanel(props: InstalledProps) {
  const { snapshot, query, onOpenDailyConfig, onPublish } = props
  const state = useInstalled('skill', props)
  const [editing, setEditing] = useState<CapabilityView>()
  const installed = [...state.entries.values()].filter(item => matches(item, query))
  const local = snapshot?.local_skills?.filter(item => matches(item, query)) ?? []
  function secondaryActions({ slug, name, summary = '', origin }: { slug: string; name: string; summary?: string; origin: 'installed' | 'workspace' | 'user_home' }) {
    return onPublish ? <button type="button" className="mp-ghost-btn"
      onClick={() => onPublish({ kind: 'skill', slug, name, summary, origin })}>上架到商城</button> : null
  }
  function primaryAction(slug: string) {
    return onOpenDailyConfig ? <button type="button" className="p2p-btn p2p-btn--primary mp-cta" onClick={() =>
      onOpenDailyConfig('请在当前对话中试用 Skill「' + slug + '」，先说明它需要哪些输入。')}>在对话中试用</button> : null
  }
  return <div className="mp-stack">
    {state.notice}
    {!editing && state.error && <PageNotice tone="danger" role="alert">{state.error}</PageNotice>}
    {!installed.length && !local.length ? state.vacant : <div className="mp-grid">
      {installed.map(entry => {
        const { slug, name, summary, capability, access_tier } = entry
        const preview = capability?.content || snapshot?.items.find(item => item.kind === 'skill' && item.slug === slug
          && item.installed && item.sha256 && item.sha256 === (capability?.sha256 || item.installed_sha256))?.preview
        return <article className="mp-card craft-stagger-item" key={slug} data-skill={slug} data-kubai-trigger="" style={{ '--sk-index': installed.indexOf(entry) } as React.CSSProperties}>
          <MarketplaceCover item={{ kind: 'skill', name, slug, category: capability?.category, badge: 'Skill' }} />
          <div className="mp-card__body">
            <div className="mp-card__head">
              <strong className="mp-card__title">{name}</strong>
              {access_tier && <span className="mp-tag">{tiers[access_tier]}</span>}
            </div>
            {name !== slug && <code>{slug}</code>}
            {summary && <p className="mp-card__desc mp-card__desc--clamp">{summary}</p>}
            <details className="mp-disclosure">
              <summary><ChevronRight size={13} className="mp-disclosure__chev" aria-hidden /><span>预览 SKILL.md</span></summary>
              {preview ? <pre className="mp-code">{preview}</pre> : <p className="mp-card__desc">服务未返回正文。</p>}
            </details>
            <OptimisticControls entry={entry} busy={state.busy} write={state.write} />
          </div>
          <footer className="mp-card__foot">
            <div className="mp-foot-links">
              {secondaryActions({ ...entry, origin: 'installed' })}
              {capability && <button type="button" className="mp-ghost-btn" disabled={state.busy}
                onClick={() => { state.clearError(); setEditing(capability) }}>编辑</button>}
              <CraftPopconfirm title={`卸载「${name}」？`} description="这会移除本机的 Skill。"
                onConfirm={async () => { await state.write(slug, { method: 'DELETE' }) }} trigger={<button type="button" className="mp-ghost-btn mp-ghost-btn--danger" disabled={state.busy}>卸载</button>} />
            </div>
            {primaryAction(slug)}
          </footer>
        </article>
      })}
      {local.map((item, index) => <article className="mp-card craft-stagger-item" key={item.source + '/' + item.slug} data-local-skill={item.slug} data-kubai-trigger="" style={{ '--sk-index': installed.length + index } as React.CSSProperties}>
        <MarketplaceCover item={{ kind: 'skill', name: item.name, slug: item.slug, badge: item.source === 'workspace' ? '工作区' : '用户目录' }} />
        <div className="mp-card__body">
          <div className="mp-card__head">
            <strong className="mp-card__title">{item.name}</strong>
            <span className="mp-tag">{item.source === 'workspace' ? '本机工作区' : '用户目录'}</span>
          </div>
          <div className="mp-card__sub"><code>.agents/skills/{item.slug}/SKILL.md</code></div>
          {item.summary && <p className="mp-card__desc mp-card__desc--clamp">{item.summary}</p>}
          <details className="mp-disclosure">
            <summary><ChevronRight size={13} className="mp-disclosure__chev" aria-hidden /><span>预览 SKILL.md</span></summary>
            <pre className="mp-code">{item.preview || '暂无预览'}</pre>
          </details>
        </div>
        {(onOpenDailyConfig || onPublish) && <footer className="mp-card__foot">
          <div className="mp-foot-links">{secondaryActions({ ...item, origin: item.source })}</div>
          {primaryAction(item.slug)}
        </footer>}
      </article>)}
    </div>}
    {editing && <SkillEditor item={editing} state={state} onClose={() => { setEditing(undefined); state.clearError() }} />}
  </div>
}
