/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__workbench__ModelSettingsDrawer.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Read-only Pivot2 context above the official frame. Selection and any
 * model catalog requests belong to the dedicated Settings page. */
import type { CatalogState } from '../../contracts/api'
import type { ScreenProps } from '../../registry/types'

const STATE_LABEL: Record<CatalogState, string> = {
  unverified: '目录未验证', verified: '目录已验证', empty: '目录为空', timeout: '刷新超时', unavailable: '目录不可用',
}

export default function ModelSettingsDrawer({ view, onOpenModelSettings }: Pick<ScreenProps, 'view'> & {
  readonly onOpenModelSettings: () => void
}) {
  const settings = view.settings
  const state = settings?.model_catalog?.state ?? 'unverified'
  return (
    <section className="model-drawer" aria-label="Pivot2 主脑模型">
      <div className="model-drawer__bar">
        <button type="button" className="model-drawer__toggle" onClick={onOpenModelSettings}>
          <span className="model-drawer__label">主脑模型</span>
          <span className="model-drawer__hint">前往设置</span>
        </button>
        <span className="chip" data-tone={state === 'verified' ? 'done' : 'attention'}>{STATE_LABEL[state]}</span>
        <span className="model-drawer__value" title={settings?.model ?? undefined}>{settings?.model || '未选择'}</span>
      </div>
    </section>
  )
}
