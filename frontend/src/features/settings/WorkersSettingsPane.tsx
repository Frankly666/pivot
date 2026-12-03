import type { ScreenProps } from '../../registry/types'
import { Button } from '../../ui/primitives'

export default function WorkersSettingsPane({ view, dispatch }: ScreenProps) {
  return (
    <div className="mission-chat-list">
      {view.workers.length === 0 ? <p className="mission-card__summary">暂无已接入执行机</p> : null}
      {view.workers.map((w) => (
        <div key={w.id} className="mission-card">
          <div className="mission-col__head">
            <strong>{w.name}</strong>
            <span className="chip" data-tone={w.paused ? 'attention' : 'running'}>
              {w.paused ? '已暂停' : '在线'}
            </span>
          </div>
          <p className="mission-card__summary">标签：{JSON.stringify(w.labels)}</p>
          <div className="pivot-topbar__actions">
            <Button onClick={() => void dispatch.toggleWorker(w.id, !w.paused)}>
              {w.paused ? '恢复接单' : '暂停接单'}
            </Button>
            <Button disabled title="当前执行器未声明 inject 能力">中途插话</Button>
          </div>
        </div>
      ))}
    </div>
  )
}
