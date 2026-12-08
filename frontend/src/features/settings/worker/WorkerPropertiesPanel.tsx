/** Multica agent/runtime properties panel content (right ResizablePanel). */
import type { ReactNode } from 'react'
import { WorkerVisibilityBadge } from './WorkerSettingsCard'

interface Props {
  readonly modelLabel: string
  readonly enabled: boolean
  readonly visibility: ReactNode
  readonly classLabel: string
}

export default function WorkerPropertiesPanel({
  modelLabel, enabled, visibility, classLabel,
}: Props) {
  return (
    <div className="worker-properties" data-mc="object-properties">
      <div className="worker-properties__block">
        <div className="worker-properties__label">工具类</div>
        <div className="worker-properties__value">{classLabel}</div>
      </div>
      <div className="worker-properties__block">
        <div className="worker-properties__label">模型</div>
        <div className="worker-properties__value">{modelLabel}</div>
      </div>
      <div className="worker-properties__block">
        <div className="worker-properties__label">状态</div>
        <div className="worker-properties__value">{enabled ? '已启用' : '已停用'}</div>
      </div>
      <div className="worker-properties__block">
        <div className="worker-properties__label">可见性</div>
        <div className="worker-properties__value">{visibility ?? <WorkerVisibilityBadge label="可接 worker" />}</div>
      </div>
    </div>
  )
}
