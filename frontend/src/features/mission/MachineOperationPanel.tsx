import { AlertTriangle, CheckCircle2, ClipboardList, LoaderCircle, Play, Server, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { requestUuid } from '../../lib/ids'
import { CraftSelect } from '../../ui/CraftSelect'
import type { MachineOperationContext, MachineOperationKind, MachineOperationResult, MachineOperationRequest } from '../../contracts/machineOperations'

const envLabels: Record<string, string> = {
  production: '生产',
  staging: '预发布',
  development: '开发',
}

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

  return <section className="mop" data-machine-operation-panel aria-label="机器操作">
    <div className="mop__head">
      <div className="mop__title"><Server size={14} aria-hidden /><span>受控机器操作</span></div>
      <button type="button" aria-label="关闭机器操作" onClick={onClose} className="mop__close"><X size={14} aria-hidden /></button>
    </div>
    <div className="mop__grid">
      <div className="mop__field"><span>目标机器</span>
        <CraftSelect
          value={worker?.id ?? ''}
          onChange={setWorkerId}
          disabled={!availableWorkers.length}
          ariaLabel="目标机器"
          placeholder="暂无可用工作机"
          className="mop__select"
          options={availableWorkers.map(item => ({ value: item.id, label: item.name || item.id }))}
        />
      </div>
      <div className="mop__field"><span>环境</span>
        <CraftSelect
          value={environment}
          onChange={setEnvironment}
          ariaLabel="环境"
          className="mop__select"
          options={[
            { value: 'production', label: '生产' },
            { value: 'staging', label: '预发布' },
            { value: 'development', label: '开发' },
          ]}
        />
      </div>
      <div className="mop__field"><span>操作类型</span>
        <CraftSelect
          value={operation}
          onChange={next => { setOperation(next as MachineOperationKind); setPlanned(false); setResult(null) }}
          ariaLabel="操作类型"
          className="mop__select"
          options={Object.entries(operationLabels).map(([value, label]) => ({ value, label }))}
        />
      </div>
    </div>
    <div className="mop__pills" aria-label="快捷操作">
      {(['install', 'configure', 'check-deploy', 'logs', 'update'] as const).map(value => <button key={value} type="button" onClick={() => { setOperation(value); setPlanned(false); setResult(null) }} className={`mop__pill${operation === value ? ' is-active' : ''}`}>{operationLabels[value]}</button>)}
    </div>
    {!planned ? <button type="button" onClick={() => setPlanned(true)} disabled={!worker} className="mop__cta"><ClipboardList size={14} aria-hidden />生成执行计划</button> : <div className="mop__plan">
      <p className="mop__plan-title">计划将通过受控 capability 执行</p>
      <p className="mop__plan-meta">{operationLabels[operation]} · {worker?.name ?? '未选择机器'} · {envLabels[environment] ?? environment}</p>
      <p className="mop__plan-meta">不会执行任意 shell。请确认目标和环境后再执行。</p>
      <button type="button" onClick={() => void execute()} disabled={busy} className="mop__cta">
        {busy ? <LoaderCircle size={14} className="animate-spin" aria-hidden /> : <Play size={14} aria-hidden />}确认并执行
      </button>
      {unavailable && <p className="mop__warn"><AlertTriangle size={14} aria-hidden />当前控制面未声明机器操作能力，确认后会显示不可用，不会执行。</p>}
    </div>}
    {result && <div className="mop__result" role={result.status === 'failed' || result.status === 'unavailable' ? 'alert' : 'status'}>
      <p className="mop__result-head">{result.status === 'succeeded' ? <CheckCircle2 size={14} className="mop__ok" aria-hidden /> : result.status === 'unavailable' || result.status === 'failed' ? <AlertTriangle size={14} className="mop__wait" aria-hidden /> : <LoaderCircle size={14} className="animate-spin" aria-hidden />}{result.summary}</p>
      {!!result.logs?.length && <pre className="mop__logs">{result.logs.join('\n')}</pre>}
    </div>}
  </section>
}

