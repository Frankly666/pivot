import type { TaskReferenceFact, WorkActivityFact } from './workActivityFacts'

const labels: Record<WorkActivityFact | TaskReferenceFact, string> = {
  'task-created': '任务已创建',
  'task-linked': '已关联任务',
  'worker-claimed': 'Worker 已领取',
  'receipt-received': '收到回执',
  'artifact-registered': '产物已登记',
}

export function WorkActivityLabel({ fact }: { fact: WorkActivityFact | TaskReferenceFact }) {
  return <span data-work-activity-fact={fact}>{labels[fact]}</span>
}

export function WorkActivity({ facts }: { facts: readonly WorkActivityFact[] }) {
  if (!facts.length) return null
  return <div data-work-activity="" role="status" aria-label="卡片执行动态"
    className="flex min-w-0 flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
    {facts.map(fact => <WorkActivityLabel key={fact} fact={fact} />)}
  </div>
}
