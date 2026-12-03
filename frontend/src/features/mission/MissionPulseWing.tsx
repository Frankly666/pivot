import type { MissionFilter } from './missionProjection'

const ROWS: readonly { id: MissionFilter; label: string; state: string }[] = [
  { id: 'attention', label: '需要你拍板', state: 'attention' },
  { id: 'running', label: '后台运行中', state: 'running' },
  { id: 'completed', label: '最近已完成', state: 'done' },
]

export function MissionPulseWing({
  connected,
  paused,
  counts,
  activeFilter,
  workerCount,
  onSelectFilter,
}: {
  readonly connected: boolean
  readonly paused: boolean
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly activeFilter: MissionFilter
  readonly workerCount: number
  readonly onSelectFilter: (next: MissionFilter) => void
}) {
  return (
    <aside className="mission-wing" data-mission-pulse-wing aria-label="任务脉搏">
      <div className="mission-wing__head">
        <span>任务脉搏</span>
        <span className="mission-wing__state">
          <span className="dot" data-state={!connected ? 'archived' : paused ? 'attention' : 'done'} />
          {!connected ? '离线' : paused ? '已暂停' : '运行中'}
        </span>
      </div>
      <div className="mission-wing__metrics">
      {ROWS.map((row) => (
        <button
          key={row.id}
          type="button"
          className={`mission-pulse-row ${activeFilter === row.id ? 'is-active' : ''}`}
          onClick={() => onSelectFilter(activeFilter === row.id ? 'all' : row.id)}
        >
          <span className="mission-pulse-row__left">
            <span className="dot" data-state={row.state} />
            <span>{row.label}</span>
          </span>
          <span className="mission-pulse-row__val">{counts[row.id]}</span>
        </button>
      ))}
      </div>
      <div className="mission-wing__foot">
        <span>活跃沙箱 / 节点</span>
        <span>{connected ? `${workerCount} 在线` : '未连接'}</span>
      </div>
    </aside>
  )
}
