import { Suspense } from 'react'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { resolveArtifactRenderer } from '../../registry/renderers'
import type { ConsoleDispatch } from '../../registry/types'
import { CheckGlyph } from '../../ui/primitives'

function taskStatus(item: WorkItemDto, gate: GateDto | undefined) {
  if (gate?.kind === 'review') return { tone: 'review', label: '待验收' }
  if (gate?.kind === 'approval') return { tone: 'approval', label: '待批准' }
  if (gate?.kind === 'clarify') return { tone: 'clarify', label: '等你回答' }
  if (item.state === 'failed') return { tone: 'failed', label: '受阻' }
  if (item.state === 'waiting') return { tone: 'review', label: '待拍板' }
  return null
}

export function MissionCard({
  item,
  gate,
  dispatch,
  onOpenDetail,
}: {
  readonly item: WorkItemDto
  readonly gate: GateDto | undefined
  readonly dispatch: ConsoleDispatch
  readonly onOpenDetail: (item: WorkItemDto) => void
}) {
  const isAttention = item.state === 'waiting' || item.state === 'failed'
  const isRunning = item.state === 'queued' || item.state === 'working'
  const status = taskStatus(item, gate)
  const identity = item.repo || 'Pivot'
  const updated = new Date(item.updated_at).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })

  return (
    <article
      className={`mission-card ${isAttention ? 'is-attention' : ''}`}
      data-mission-card-id={item.id}
      tabIndex={0}
      aria-label={`查看任务：${item.goal}`}
      onKeyDown={(event) => {
        if (event.key === 'Enter' && event.target === event.currentTarget) {
          event.preventDefault()
          onOpenDetail(item)
        }
      }}
      onClick={() => onOpenDetail(item)}
    >
      <header className="mission-card__head">
        <div className="mission-card__identity">
          {item.priority <= 1 ? <span className={`mission-card__priority is-p${item.priority}`}>P{item.priority}</span> : null}
          <span className="mission-card__repo" title={identity}>{identity}</span>
        </div>
        {status ? (
          <span className={`mission-action-badge is-${status.tone}`}>
            <span className="mission-action-badge__dot" aria-hidden="true" />{status.label}
          </span>
        ) : (
          <span className={isRunning ? 'mission-live-timer' : 'mission-card__time'}>
            {isRunning ? <span className="mission-live-timer__dot" aria-hidden="true" /> : null}
            {isRunning ? (item.state === 'queued' ? '排队中' : '运行中') : updated}
          </span>
        )}
      </header>

      <h3 className="mission-card__title" title={item.goal}>{item.goal}</h3>
      <div className="mission-card__body">
        <p className={`mission-card__summary ${isRunning ? 'is-pulse' : ''}`}>
          {item.blocker || item.latest_result || item.next_action || (isRunning ? '正在执行任务，等待最新结果' : '等待处理')}
        </p>
        {!isRunning && item.next_action ? <p className="mission-card__secondary">{item.next_action}</p> : null}
      </div>

      {item.artifacts.length > 0 ? (
        <div className="mission-card__evidence" onClick={(e) => e.stopPropagation()}>
          {item.artifacts.map((art) => {
            const Renderer = resolveArtifactRenderer(art.kind)
            return (
              <Suspense key={art.sha256} fallback={<span className="chip">{art.title}</span>}>
                <Renderer artifact={art} />
              </Suspense>
            )
          })}
        </div>
      ) : null}

      <footer className="mission-card__foot" onClick={(e) => e.stopPropagation()}>
        <span className="mission-card__foot-meta">{isRunning ? '任务进行中' : '详情'}</span>
        <div className="mission-card__actions">
          {gate?.kind === 'approval' ? (
            <>
              <button type="button" className="mission-act-btn is-ghost" onClick={() => void dispatch.resolveGate(gate.id, 'reject')}>拒绝</button>
              <button type="button" className="mission-act-btn is-primary" onClick={() => void dispatch.resolveGate(gate.id, 'approve')}><CheckGlyph />批准执行</button>
            </>
          ) : null}
          {gate?.kind === 'review' ? (
            <>
              <button type="button" className="mission-act-btn is-ghost" onClick={() => void dispatch.resolveGate(gate.id, 'rework', '需要继续调整')}>返工</button>
              <button type="button" className="mission-act-btn is-primary" onClick={() => void dispatch.resolveGate(gate.id, 'accept')}><CheckGlyph />采纳</button>
            </>
          ) : null}
          {isRunning ? <button type="button" className="mission-act-btn is-ghost is-danger" onClick={() => void dispatch.cancelItem(item.id)}>中断</button> : null}
        </div>
      </footer>
    </article>
  )
}
