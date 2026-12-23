// Official zero-kernel-edit reference frontend UIPluginBundle: Runtime Pulse.
import { createElement, lazy } from 'react'
import type { StatusBarSlotProps, UIPluginBundle } from '../../frontend/src/registry/plugins'

const PulseBadge = lazy(async () => ({
  default: function RuntimePulseBadge({ connected }: StatusBarSlotProps) {
    if (!connected) return null
    return createElement(
      'span',
      { 'data-runtime-pulse': 'online', title: '运行脉搏扩展已挂载' },
      '脉搏正常',
    )
  },
}))

const bundle: UIPluginBundle = {
  id: 'ext.runtime-pulse',
  name: '运行脉搏',
  views: [
    {
      statusBar: {
        id: 'runtime-pulse-badge',
        title: '运行脉搏',
        order: 80,
        mount: PulseBadge,
      },
    },
  ],
}

export default bundle
