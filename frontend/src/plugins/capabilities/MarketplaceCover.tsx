import BookOpen from 'kubai-icons-react/duotone/icons/book-open'
import Server from 'kubai-icons-react/duotone/icons/server'
import Workflow from 'kubai-icons-react/duotone/icons/workflow'
import type { MarketplaceItem } from '../../contracts/marketplace'
import { isSafeImageSrc } from '../../ui/attachmentPreview'
import { KubaiIcon } from '../../ui/KubaiIcon'

export function MarketplaceCover({ item }: { readonly item: MarketplaceItem }) {
  const Icon = item.kind === 'plugin' ? Workflow : item.kind === 'mcp' ? Server : BookOpen
  return <span className="mp-cover" aria-hidden>
    {item.cover_url && isSafeImageSrc(item.cover_url)
      ? <img src={item.cover_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
      : <KubaiIcon icon={Icon} size={18} color="var(--p2-accent)" aria-hidden />}
  </span>
}
