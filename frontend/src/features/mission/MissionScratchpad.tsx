import { useState } from 'react'
import { Button } from '../../ui/primitives'

export function MissionScratchpad({
  onSendToComposer,
}: {
  readonly onSendToComposer: (text: string) => void
}) {
  const [text, setText] = useState('')
  return (
    <aside className="mission-wing" data-mission-scratchpad aria-label="随手便签">
      <div className="mission-wing__head">
        <span>随手便签</span>
        <span>内存暂存</span>
      </div>
      <textarea
        className="mission-scratchpad__pad"
        value={text}
        placeholder="记下临时想法或任务要点…"
        onChange={(e) => setText(e.target.value)}
      />
      {text.trim() ? (
        <Button tone="primary" onClick={() => onSendToComposer(text.trim())}>
          带入输入框
        </Button>
      ) : null}
    </aside>
  )
}
