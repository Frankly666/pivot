import { useCallback, useMemo, useRef, useState } from 'react'
import type { GateDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch, ScreenProps } from '../../registry/types'
import { Button, Modal, PivotMark } from '../../ui/primitives'
import { MissionBoardColumn } from './MissionBoardColumn'
import { MissionComposer } from './MissionComposer'
import { MissionPulseWing } from './MissionPulseWing'
import { MissionScratchpad } from './MissionScratchpad'
import { MissionToolbar } from './MissionToolbar'
import { buildMissionProjection, type MissionFilter } from './missionProjection'

function ClarifyCard({ gate, dispatch }: { readonly gate: GateDto; readonly dispatch: ConsoleDispatch }) {
  const [answer, setAnswer] = useState('')
  const question = String(gate.payload.question ?? '请补充信息')
  return (
    <div className="mission-clarify" data-clarify-gate={gate.id}>
      <strong>等待回答</strong>
      <p className="mission-card__summary">{question}</p>
      <div className="mission-clarify__form">
        <input
          className="mission-clarify__input"
          value={answer}
          placeholder="输入回答…"
          onChange={(e) => setAnswer(e.target.value)}
        />
        <Button tone="primary" disabled={!answer.trim()} onClick={() => void dispatch.resolveGate(gate.id, 'answer', answer.trim())}>
          提交回答
        </Button>
      </div>
    </div>
  )
}

export default function MissionControlStage({ view, dispatch }: ScreenProps) {
  const [filter, setFilter] = useState<MissionFilter>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [seedText, setSeedText] = useState('')
  const [selectedItem, setSelectedItem] = useState<WorkItemDto | null>(null)
  const [scratchpadText, setScratchpadText] = useState('')
  const [scratchpadOpen, setScratchpadOpen] = useState(false)
  const scratchpadToggleRef = useRef<HTMLButtonElement>(null)
  const closeScratchpad = useCallback(() => setScratchpadOpen(false), [])

  const proj = useMemo(() => buildMissionProjection(view.items, filter, searchQuery), [view.items, filter, searchQuery])
  const clarifyGates = view.gates.filter((g) => g.kind === 'clarify' && g.state === 'open')

  return (
    <div className="mission-stage" data-mission-control-stage>
      <MissionToolbar
        filter={filter}
        counts={proj.counts}
        searchQuery={searchQuery}
        onSelectFilter={setFilter}
        onSearchChange={setSearchQuery}
        scratchpadControl={() => { setScratchpadOpen((open) => !open) }}
        scratchpadOpen={scratchpadOpen}
        scratchpadToggleRef={scratchpadToggleRef}
      />

      <div className="mission-wall-scroll">
        <div className="mission-canvas">
          <MissionPulseWing
            connected={view.connected}
            paused={view.paused}
            counts={proj.counts}
            activeFilter={filter}
            workerCount={view.workers.length}
            onSelectFilter={setFilter}
          />

          <main className="mission-canvas__main">
            {!view.connected ? (
              <div className="mission-empty" data-mission-offline>
                <span className="mission-empty__mark"><PivotMark /></span>
                <h1>控制面未连接 · 当前不展示模拟数据</h1>
                <p>请确认本地 Pivot 控制面服务运行正常，恢复后可手动重新连接。</p>
                <div className="mission-composer__toolbar">
                  <Button onClick={dispatch.retryConnect}>重新连接</Button>
                </div>
              </div>
            ) : (
              <>
                {clarifyGates.map((g) => <ClarifyCard key={g.id} gate={g} dispatch={dispatch} />)}
                {view.items.length === 0 ? (
                  <div className="mission-empty" data-super-empty>
                    <span className="mission-empty__mark"><PivotMark /></span>
                    <h1>有什么交给我处理？</h1>
                    <p>直接提问当场回答；后台工作任务自动排队执行，需要拍板时回到这里。</p>
                  </div>
                ) : (
                  <div className="mission-board" data-mission-board>
                    {proj.sections.map((sec) => (
                      <MissionBoardColumn
                        key={sec.bucket}
                        section={sec}
                        gates={view.gates}
                        dispatch={dispatch}
                        onOpenDetail={setSelectedItem}
                      />
                    ))}
                  </div>
                )}
                {view.messages.length > 0 ? (
                  <div className="mission-chat-list" data-mission-messages>
                    {view.messages.slice(-6).map((m) => (
                      <div key={m.id} className="mission-chat-item">
                        <strong>{m.role === 'user' ? '你' : 'Pivot'}：</strong>
                        <span>{m.text}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </>
            )}
          </main>

          <MissionScratchpad text={scratchpadText} onTextChange={setScratchpadText} onSendToComposer={setSeedText} />
        </div>
      </div>

      <MissionComposer
        connected={view.connected}
        activeTurnId={view.activeTurnId}
        seedText={seedText}
        onSend={(txt) => dispatch.sendMessage(txt)}
      />

      {scratchpadOpen ? <MissionScratchpad isDrawer text={scratchpadText} onTextChange={setScratchpadText} onSendToComposer={(text) => { setSeedText(text); closeScratchpad(); scratchpadToggleRef.current?.focus() }} onClose={closeScratchpad} returnFocusRef={scratchpadToggleRef} /> : null}

      {selectedItem ? (
        <Modal title={selectedItem.goal} onClose={() => setSelectedItem(null)}>
          <span className="chip">{selectedItem.plugin} · {selectedItem.state}</span>
          <p>{selectedItem.latest_result || selectedItem.blocker || '进行中'}</p>
          {selectedItem.state === 'done' || selectedItem.state === 'waiting' ? (
            <Button onClick={() => void dispatch.sendMessage(`基于 #${selectedItem.id} 继续`, selectedItem.id)}>
              基于此项继续
            </Button>
          ) : null}
        </Modal>
      ) : null}
    </div>
  )
}
