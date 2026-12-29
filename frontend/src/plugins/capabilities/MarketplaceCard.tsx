import { BadgeCheck } from 'lucide-react'
import type { MarketplaceItem } from '../../contracts/marketplace'
import { tiers } from './definitions'
import { MarketplaceCover } from './MarketplaceCover'

export function listingMeta(item: MarketplaceItem) {
  return [...new Set([item.version, item.publisher, item.catalog_name].filter(Boolean))].join(' · ')
}

export function MarketplaceCard({ item, categoryLabel, busy, onInspect, onInstall }: {
  item: MarketplaceItem
  categoryLabel: string
  busy: boolean
  onInspect: (item: MarketplaceItem) => void
  onInstall: (item: MarketplaceItem) => void
}) {
  const missingEnv = item.env_keys.some(k => !item.env_status[k])
  const label = item.installed ? (item.update_available ? (item.update_hold_reason ? '审核更新' : '更新') : '已安装')
    : item.review_required ? '审核并安装' : '安装'
  return <article className="mp-card" data-mp-card={item.id}>
    <button type="button" className="mp-card__cover-btn" data-kubai-trigger="" aria-label={'查看 ' + item.name + ' 详情'} onClick={() => onInspect(item)}>
      <MarketplaceCover item={item} />
    </button>
    <div className="mp-card__body">
      <div className="mp-card__head">
        <span className="mp-card__title">
          <strong>{item.name}</strong>
          {item.verified && <BadgeCheck size={14} className="mp-verified" aria-label="已验证" />}
        </span>
      </div>
      <div className="mp-card__sub">{listingMeta(item)}</div>
      {item.summary && <p className="mp-card__desc mp-card__desc--clamp">{item.summary}</p>}
      <div className="mp-actions">
        <span className="mp-tag">{tiers[item.access_tier]}</span>
        {categoryLabel && <span className="mp-tag">{categoryLabel}</span>}
        {missingEnv && <span className="mp-warning">缺少环境变量</span>}
        {item.update_hold_reason && <span className="mp-warning">升级待审</span>}
      </div>
    </div>
    <footer className="mp-card__foot">
      <button type="button" className="mp-ghost-btn" onClick={() => onInspect(item)}>查看详情</button>
      <button type="button" className={item.installed && !item.update_available ? 'mp-ghost-btn' : 'p2p-btn p2p-btn--primary mp-cta'}
        disabled={busy} onClick={() => item.installed || item.review_required ? onInspect(item) : onInstall(item)}>{label}</button>
    </footer>
  </article>
}
