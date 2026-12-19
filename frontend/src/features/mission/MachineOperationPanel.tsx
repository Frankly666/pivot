import { AlertTriangle, CheckCircle2, ClipboardList, LoaderCircle, Play, Server, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { requestUuid } from '../../lib/ids'
import type { MachineOperationContext, MachineOperationKind, MachineOperationResult, MachineOperationRequest } from '../../contracts/machineOperations'

const operationLabels: Record<MachineOperationKind, string> = {
  install: '安装',
  configure: '配置',
  'check-deploy': '检查部署',
  logs: '查看日志',
  update: '更新服务',
}

export function MachineOperationPanel({ context, onClose }: {
  readonly context?: MachineOperationContext
  readonly onClose: () => void
}) {
  const workers = context?.workers ?? []
  const availableWorkers = useMemo(() => workers.filter(worker => !worker.revoked), [workers])
  const [operation, setOperation] = useState<MachineOperationKind>('check-deploy')
  const [workerId, setWorkerId] = useState(() => availableWorkers[0]?.id ?? '')
  const [environment, setEnvironment] = useState('production')
  const [planned, setPlanned] = useState(false)
  const [result, setResult] = useState<MachineOperationResult | null>(null)
  const [busy, setBusy] = useState(false)

  const worker = availableWorkers.find(item => item.id === workerId) ?? availableWorkers[0]
  const request = worker ? {
    operation, worker_id: worker.id, environment, request_id: requestUuid(), confirmed: true as const,
  } satisfies MachineOperationRequest : null
  const unavailable = !context?.execute || !worker

  const execute = async () => {
    if (!request || !context?.execute || busy) {
      setResult({ status: 'unavailable', summary: worker ? '控制面尚未提供机器操作接口，已保留执行计划。' : '没有可用的工作机。' })
      return
    }
    setBusy(true)
    setResult({ status: 'running', summary: '已提交受控操作，正在等待控制面回报。' })
    try {
      setResult(await context.execute(request))
    } catch (error) {
      setResult({ status: 'unavailable', summary: error instanceof Error ? error.message : '机器操作接口不可用，未执行。' })
    } finally {
      setBusy(false)
    }
  }

  return <section className="mb-2 rounded-lg border border-border bg-muted/35 p-3 text-xs" data-machine-operation-panel aria-label="机器操作">
    <div className="mb-2 flex items-center justify-between gap-2">
      <div className="flex min-w-0 items-center gap-2 font-medium"><Server size={14} aria-hidden /><span>受控机器操作</span></div>
      <button type="button" aria-label="关闭机器操作" onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-accent"><X size={14} aria-hidden /></button>
    </div>
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      <label className="grid gap-1"><span className="text-muted-foreground">目标机器</span>
        <select value={worker?.id ?? ''} onChange={event => setWorkerId(event.target.value)} disabled={!availableWorkers.length} className="rounded border border-border bg-background px-2 py-1.5">
          {!availableWorkers.length && <option value="">暂无可用工作机</option>}
          {availableWorkers.map(item => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}
        </select>
      </label>
      <label className="grid gap-1"><span className="text-muted-foreground">环境</span>
        <select value={environment} onChange={event => setEnvironment(event.target.value)} className="rounded border border-border bg-background px-2 py-1.5">
          <option value="production">生产</option><option value="staging">预发布</option><option value="development">开发</option>
        </select>
      </label>
      <label className="grid gap-1"><span className="text-muted-foreground">操作类型</span>
        <select value={operation} onChange={event => { setOperation(event.target.value as MachineOperationKind); setPlanned(false); setResult(null) }} className="rounded border border-border bg-background px-2 py-1.5">
          {Object.entries(operationLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
    </div>
    <div className="mt-2 flex flex-wrap gap-1.5" aria-label="快捷操作">
      {(['install', 'configure', 'check-deploy', 'logs', 'update'] as const).map(value => <button key={value} type="button" onClick={() => { setOperation(value); setPlanned(false); setResult(null) }} className={`rounded-full border px-2 py-1 ${operation === value ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground'}`}>{operationLabels[value]}</button>)}
    </div>
    {!planned ? <button type="button" onClick={() => setPlanned(true)} disabled={!worker} className="mt-3 inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground disabled:opacity-50"><ClipboardList size={14} aria-hidden />生成执行计划</button> : <div className="mt-3 rounded-md border border-border bg-background p-2.5">
      <p className="font-medium">计划将通过受控 capability 执行</p>
      <p className="mt-1 text-muted-foreground">{operationLabels[operation]} · {worker?.name ?? '未选择机器'} · {environment}</p>
      <p className="mt-1 text-muted-foreground">不会执行任意 shell。请确认目标和环境后再执行。</p>
      <button type="button" onClick={() => void execute()} disabled={busy} className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 font-medium text-primary-foreground disabled:opacity-60">
        {busy ? <LoaderCircle size={14} className="animate-spin" aria-hidden /> : <Play size={14} aria-hidden />}确认并执行
      </button>
      {unavailable && <p className="mt-2 flex items-center gap-1 text-amber-700 dark:text-amber-300"><AlertTriangle size={14} aria-hidden />当前控制面未声明机器操作能力，确认后会显示不可用，不会执行。</p>}
    </div>}
    {result && <div className="mt-2 rounded-md border border-border bg-background p-2" role={result.status === 'failed' || result.status === 'unavailable' ? 'alert' : 'status'}>
      <p className="flex items-center gap-1.5 font-medium">{result.status === 'succeeded' ? <CheckCircle2 size={14} className="text-green-600" aria-hidden /> : result.status === 'unavailable' || result.status === 'failed' ? <AlertTriangle size={14} className="text-amber-600" aria-hidden /> : <LoaderCircle size={14} className="animate-spin" aria-hidden />}{result.summary}</p>
      {!!result.logs?.length && <pre className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 font-mono text-[11px]">{result.logs.join('\n')}</pre>}
    </div>}
  </section>
}

