import { AlertTriangle } from 'lucide-react'
import { AnimatePresence } from './boardMotion'
import { BoardDock, GlobalStageScrim } from './BoardDock'
import { CardShatterOverlay } from './CardExitPhysics'
import { GateDecisionOverlay } from './GateDecision'
import { TaskPanel } from './TaskPanel'
import { TaskDrawerFrame } from './TaskDrawerFrame'
import { TaskBrief } from './TaskBrief'
import { TaskGitPreview } from './TaskGitEvidence'
import { TASK_DESKTOP_KEYS } from './taskDrawerKeyboard'
import { GlobalStageResizeHandles } from './GlobalStageResizeHandles'
import type { StageWidthPref } from '../../lib/stageWidthPrefs'

type Props = Record<string, any>
export function OrcaChatDrawer(props: Props) {
  const { rootRef, open, layout, drawerMode, boardFilter, desktop, sidebarCollapsed, children, showGlobal, globalOpen, onClose,
    selectedItem, scope, dismissLayer, title, side, detailContext, state, transport, close, setSide, activeGateModel, gates,
    gateMinimized, gateItem, gateKey, setMinimizedGateKey, onAction, detailState, git, detailError, setRetry,
    briefContext, taskMessages, onOpenExecutors, chat, stageWidthPref, stageWidthPx, stageViewportWidth, stageSidebarWidth,
    onStageWidthChange } = props
  return (
    <div ref={rootRef} data-peek-open={open || undefined} data-peek-layout={layout}
      data-drawer-mode={drawerMode} data-drawer-active={drawerMode}
      data-board-filter={boardFilter} data-desktop-board={desktop ? '' : undefined}
      data-sidebar-collapsed={sidebarCollapsed ? 'true' : undefined}
      data-task-board-docked={selectedItem && side !== 'terminal' && side !== 'diff' && layout === 'dock' ? '' : undefined}
      className="group/peek pivot-workspace flex min-h-0 flex-1 flex-row">
      <div data-peek-content="" inert={open && layout === 'float'}>
        {children}
      </div>
      <AnimatePresence>
      {showGlobal ? (
        <GlobalStageScrim key="global-scrim" onClose={onClose} />
      ) : null}
      {selectedItem || globalOpen ? (
        <BoardDock key="conversation" continuityTaskId={selectedItem?.id} data-orca-chat-panel="" data-right-drawer={selectedItem ? 'task' : 'global'}
          data-has-drawer-frame={selectedItem ? 'true' : undefined}
          data-stage-width-mode={!selectedItem ? stageWidthPref?.mode : undefined}
          data-stage-wide={!selectedItem && (stageWidthPref?.mode === 'wide' || (stageWidthPx ?? 0) >= 940) ? 'true' : undefined}
          style={!selectedItem && (stageViewportWidth ?? 0) >= 768 ? { '--global-stage-width': `${stageWidthPx}px` } as React.CSSProperties : undefined}
          className="absolute z-30 flex flex-col [-webkit-app-region:no-drag] right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher"
          onKeyDown={(event) => {
            // Desktop tasks also have focusable board controls outside this aside.
            if (selectedItem && layout === 'dock' && matchMedia(TASK_DESKTOP_KEYS).matches) return
            if (showGlobal) return
            if (event.key !== 'Escape' || (event.target as HTMLElement).closest('[data-takeover-terminal]')
              || event.defaultPrevented || event.nativeEvent.isComposing) return
            dismissLayer(event.target as HTMLElement, event.currentTarget)
          }}
          role="dialog" aria-modal="false" aria-label={title}>
          {!selectedItem && <GlobalStageResizeHandles stageWidthPref={stageWidthPref as StageWidthPref | undefined}
            viewportWidth={stageViewportWidth} sidebarWidth={stageSidebarWidth} onChange={onStageWidthChange} />}
          {selectedItem ? <TaskDrawerFrame span={side === 'flow' ? 'column' : side ? 'workspace' : 'none'} sidePane={side} initialLayout={layout === 'float' ? 'stack' : 'split'}>
            <TaskPanel gates={gates} key={scope} item={selectedItem} {...detailContext} workers={state.workers}
            sidePane={side} onSidePane={setSide} transport={transport} connected={state.connected} onClose={close}
            chatBlocked={Boolean(activeGateModel && !gateMinimized)}
            chatOverlay={gateItem && activeGateModel && onAction ? (
              <GateDecisionOverlay
                key={gateKey ?? activeGateModel.gate.id}
                item={gateItem}
                model={activeGateModel}
                gates={gates}
                connected={state.connected}
                stateReady={detailState === 'ready'}
                minimized={gateMinimized}
                onMinimize={() => setMinimizedGateKey(gateKey)}
                onRestore={() => setMinimizedGateKey(null)}
                onSubmit={onAction}
              />
            ) : undefined}
            gitPreview={git.active && git.activeSnapshot && <TaskGitPreview key={git.active.snapshot.id + ':' + git.active.file.id}
              snapshot={git.activeSnapshot} file={git.active.file} body={git.response?.value} failed={git.response?.failed}
              onOpenFile={file => { if (git.activeSnapshot) git.open(git.activeSnapshot, file) }}
              retry={git.retry} close={() => setSide(null, true)} />}
            notice={detailError && <div className="pivot-warning task-load-error" role="alert">
              <AlertTriangle size={16} aria-hidden />
              <span>执行记录加载失败</span>
              <button type="button" onClick={() => setRetry((n: number) => n + 1)}>重试</button>
            </div>}
            brief={<TaskBrief item={selectedItem} {...briefContext}
              gateOverlayActive={Boolean(activeGateModel)}
              resultInChat={taskMessages.some((row: any) => row.role === 'assistant' && (!row.event || row.event.kind === 'completed') &&
                row.text.trim() === selectedItem.latest_result?.trim())}
              gates={gates} workers={state.workers}
              plugin={state.plugins.find((p: any) => p.name === selectedItem.plugin)} onOpenExecutors={onOpenExecutors}
              transport={transport} connected={state.connected} onAction={onAction} />}>
            {chat}
            </TaskPanel>
          </TaskDrawerFrame> : chat}
        </BoardDock>
      ) : null}
      </AnimatePresence>
      <CardShatterOverlay />
    </div>
  )
}
