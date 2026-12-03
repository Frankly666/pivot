/** Data-driven SettingsModal: reads ONLY SETTINGS_PANES registry (F2 enforced). */

import { Suspense, useState } from 'react'
import { SETTINGS_PANES } from '../../registry/settings'
import type { ScreenProps } from '../../registry/types'
import { Button, Modal } from '../../ui/primitives'

export default function SettingsModal({
  onClose,
  ...screenProps
}: ScreenProps & { readonly onClose: () => void }) {
  const ordered = [...SETTINGS_PANES].sort((a, b) => a.order - b.order)
  const [activeId, setActiveId] = useState(ordered[0]?.id ?? '')
  const current = ordered.find((p) => p.id === activeId) ?? ordered[0]
  const Pane = current?.pane

  return (
    <Modal title="设置" onClose={onClose}>
      <div className="pivot-topbar__tabs" role="tablist">
        {ordered.map((entry) => (
          <Button
            key={entry.id}
            tone={entry.id === current?.id ? 'primary' : 'default'}
            onClick={() => setActiveId(entry.id)}
          >
            {entry.title}
          </Button>
        ))}
      </div>
      <Suspense fallback={<p className="mission-card__summary">加载中…</p>}>
        {Pane ? <Pane {...screenProps} /> : null}
      </Suspense>
    </Modal>
  )
}
