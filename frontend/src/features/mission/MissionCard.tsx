import { Suspense } from 'react'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import { resolveArtifactRenderer } from '../../registry/renderers'
import type { ConsoleDispatch } from '../../registry/types'
import { Button, CheckGlyph } from '../../ui/primitives'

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
  const tone = isAttention ? 'attention' : isRunning ? 'running' : 'done'

  return (
    <article
      className={`mission-card ${isAttention ? 'is-attention' : ''}`}
      data-mission-card-id={item.id}
      onClick={() => onOpenDetail(item)}
    >
      <div className="mission-col__head">
        <span className="chip">{item.plugin}</span>
        <span className="chip" data-tone={tone}>{item.state}</span>
      </div>

      <h3 className="mission-card__title">{item.goal}</h3>
      <p className="mission-card__summary">
        {item.blocker || item.latest_result || item.next_action || '等待处理'}
      </p>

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
        <span className="chip">P{item.priority}</span>
        <div className="pivot-topbar__actions">
          {gate?.kind === 'approval' ? (
            <>
              <Button onClick={() => void dispatch.resolveGate(gate.id, 'reject')}>拒绝</Button>
              <Button tone="primary" onClick={() => void dispatch.resolveGate(gate.id, 'approve')}>
                <CheckGlyph />批准
              </Button>
            </>
          ) : null}
          {gate?.kind === 'review' ? (
            <>
              <Button onClick={() => void dispatch.resolveGate(gate.id, 'rework', '需要继续调整')}>返工</Button>
              <Button tone="primary" onClick={() => void dispatch.resolveGate(gate.id, 'accept')}>
                <CheckGlyph />采纳
              </Button>
            </>
          ) : null}
          {isRunning ? (
            <Button onClick={() => void dispatch.cancelItem(item.id)}>取消</Button>
          ) : null}
        </div>
      </footer>
    </article>
  )
}
