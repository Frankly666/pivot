import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { SchedulePlan } from '../src/contracts/schedules'
import { actions, editor, endInstant, requestId, ruleLabel, scheduleError, toDraft } from '../src/features/schedules/schedule'
import { scheduleCommand, seedEditor } from '../src/features/schedules/scheduleText'
import { OrcaComposer } from '../src/features/mission/OrcaComposer'
import { createChatDrafts } from '../src/features/mission/chatDrafts'
import { KernelTransport, TransportError } from '../src/lib/transport'

const now = new Date('2026-12-13T18:07:00Z')
const zone = 'Asia/Shanghai'
const sample = '工作日上午 9:30 检查 Pivot2 有没有新增失败任务，有才提醒我，本月底结束。'
const reminder = '明天下午3点半提醒我开会'
const draft = toDraft(seedEditor(reminder,now,zone))
const plan: SchedulePlan = {
  id:'demo', version:4, draft,state:'active',next_run_at:'2026-12-15T07:30:00Z',unread_count:1,
  last_run:{ id:'23', trigger:'manual',status:'reminded',scheduled_at:now.toISOString(), ran_at:now.toISOString(),summary:'开会',task_ids:[],notified:true },
}

describe('explicit workspace schedule drafts', () => {
  it.each(['日程怎么设？','每天提醒我开会是什么意思','每天 10 点提醒我吗？','每周三不要提醒我','别提醒我每天读书','每天 9 点不用提醒我','今天请取消提醒我喝水',
    '代码示例：每天提醒我做事','/定时器','/scheduleX 9:00','/skill 每天提醒我','每次提醒我有什么用','每天读书','明天跑测试','每天一段\n提醒我','每天讲一段 `提醒我` 代码'])
    ('leaves %s to the existing conversation', text => expect(scheduleCommand(text)).toBeNull())
  it.each([sample,reminder,'每30分钟检查整个工作区的待处理任务','每天 15:30 提醒我喝水','请帮我每周一、三、五早上7点提醒我锻炼'])
    ('opens an editable preview for %s', text => expect(scheduleCommand(text)).toBe(text))
  it.each(['每周一到周五','每周一至周五','每周一到五'])('keeps the whole range in %s', days => {
    expect(seedEditor(days + ' 9 点提醒我签到', now, zone).weekdays).toEqual([1,2,3,4,5])
  })
  it.each(['每周五至周一','每周一至周三、周五'])('does not silently shorten %s', days => {
    const e = seedEditor(days + ' 9 点提醒我签到', now, zone)
    expect(e.weekdays).toEqual([])
    expect(() => toDraft(e)).toThrow('请至少选择一天')
  })
  it('reserves an empty explicit command without guessing a schedule', () => {
    expect(scheduleCommand('/定时 ')).toBe('')
    expect(scheduleCommand('/schedule ' + sample)).toBe(sample)
    expect(seedEditor('每天提醒我开会').at).toBe('')
    expect(seedEditor('每天9点或10点提醒我开会').at).toBe('')
    expect(() => toDraft(editor())).toThrow()
  })
  it.each([
    ['明天上午 9 点提醒我复核发布清单','2026-12-15T09:00'],
    ['明天 9 点提醒我开会','2026-12-15T09:00'],
    ['明天下午 2 点半提醒我开会','2026-12-15T14:30'],
    ['工作日上午 9:30 检查 Pivot2 有没有新增失败任务，有才提醒我','09:30'],
    ['每隔 30 分钟检查整个工作区有没有新增失败任务',''],
  ])('distinguishes minutes from optional spaces in %s', (text, at) => expect(seedEditor(text,now,zone).at).toBe(at))
  it('resolves the local day, not the UTC day, and never assigns a worker', () => {
    expect(draft).toEqual({ kind:'reminder', title:'开会', body:'开会',timezone:zone,
      schedule:{ type:'once',at:'2026-12-15T15:30' },end_at:null })
  })
  it('recognizes only the named project and maps month end to a UTC instant', () => {
    const s = toDraft(seedEditor(sample,now,zone))
    expect(s).toEqual({ kind:'inspect',title:'Pivot2 · 失败任务',body:'',repo:'Pivot2',task_id:null,watch:'failed',
      timezone:zone,schedule:{ type:'weekly',weekdays:[1,2,3,4,5],at:'09:30' },end_at:'2026-12-31T15:59:00.000Z' })
    expect(ruleLabel(s.schedule)).toBe('周一至周五 09:30')
    expect(toDraft(editor(s))).toEqual(s)
  })
  it('does not hide a missing target by broadening to the entire workspace', () => {
    const e = seedEditor('每30分钟检查新增失败任务')
    expect(() => toDraft(e)).toThrow(/范围/)
    expect(() => toDraft({ ...e, scope:'all', watch:'status' })).toThrow(/指定一张任务卡/)
    expect(toDraft({ ...e, scope:'task:tsk_1', watch:'status', body:'not executed' })).toMatchObject({ body:'',task_id:'tsk_1',repo:null })
    expect(() => toDraft({ ...e, type:'once',at:'2027-04-04T07:00',scope:'all' })).toThrow(/基线/)
  })
  it.each(['1','14','15.1','43201','not a number'])('rejects invalid interval %s', minutes => {
    expect(() => toDraft({ ...editor(draft),type:'interval',minutes })).toThrow(/分钟/)
  })
  it('does not silently shift a DST gap or choose one side of a fold', () => {
    expect(() => endInstant('2026-03-08T02:30','America/New_York')).toThrow()
    expect(() => endInstant('2026-11-01T01:30','America/New_York')).toThrow()
    expect(endInstant('2026-03-08T03:30','America/New_York')).toBe('2026-03-08T07:30:00.000Z')
  })
  it('does not hijack daily conversations, task replies or attached files', () => {
    const render = (scope:string,daily?:string,files=false, text=reminder) => {
      const drafts = createChatDrafts()
      drafts.update(scope, { text,files:files ? [{handle:'x',title:'note.txt',media_type:'text/plain',size:7}] : [] })
      return renderToStaticMarkup(<OrcaComposer working={false} onSend={vi.fn()}
        composer={{scope,daily,drafts,connected:true,transport:new KernelTransport()}} />)
    }
    expect(render('global')).toContain('预览定时计划')
    expect(render('global','day1')).not.toContain('预览定时计划')
    expect(render('tsk_1')).not.toContain('预览定时计划')
    expect(render('tsk_1',undefined,false,'/定时')).toContain('当前草稿保留')
    expect(render('global',undefined,true)).toContain('请先移除附件')
  })
})

describe('private plan API', () => {
  it('keeps read receipts and lifecycle controls independent', () => {
    expect(actions(plan)).toEqual(['read','pause','run','skip','archive'])
    expect(actions({ ...plan, state:'paused' })).toEqual(['read','resume','run','archive'])
    expect(actions({ ...plan, state:'completed' })).toEqual(['read','archive'])
    expect(actions({ ...plan, state:'archived' })).toEqual(['read'])
    expect(actions({ ...plan, state:'archived',unread_count:0 })).toEqual([])
  })
  it('sends only scoped requests, binds edits to their version and read to the displayed run', async () => {
    const calls: Array<{url:string; method:string;body:unknown}> = []
    const fetcher = vi.spyOn(globalThis,'fetch').mockImplementation(async (url,o) => {
      expect(o?.mode).toBe('same-origin')
      calls.push({url:String(url),method:o?.method ?? 'GET',body:o?.body ? JSON.parse(String(o.body)) : undefined})
      return Response.json(plan)
    })
    try {
      const api = new KernelTransport('/api/v1'), s = new AbortController().signal, id = requestId()
      expect(id).toMatch(/^[\da-f-]{36}$/)
      await api.scheduleUnread(s)
      await api.schedules(s)
      await api.scheduleRuns('a/b',s,'19')
      await api.previewSchedule(draft,s)
      await api.saveSchedule(draft,id,s)
      await api.saveSchedule(draft,id,s,plan)
      await api.scheduleAction(plan,'read',id,s)
      await api.scheduleAction(plan,'run',id,s)
      expect(calls.map(c => [c.method,c.url])).toEqual([
        ['GET','/api/v1/user/schedules/unread'],['GET','/api/v1/user/schedules'],['GET','/api/v1/user/schedules/a%2Fb/runs?before=19'],
        ['POST','/api/v1/user/schedules/preview'],['POST','/api/v1/user/schedules'],['PUT','/api/v1/user/schedules/demo'],
        ['POST','/api/v1/user/schedules/demo/read'],['POST','/api/v1/user/schedules/demo/run'],
      ])
      expect(calls.slice(3).map(c => c.body)).toEqual([draft,{draft,request_id:id},{draft,request_id:id,version:4},
        {request_id:id,version:4,through_run_id:'23'},{request_id:id,version:4}])
    } finally { fetcher.mockRestore() }
  })
  it('names conflicts and never claims a successful write after transport failure', () => {
    expect(scheduleError(new TransportError('err',409),true)).toContain('刷新')
    expect(scheduleError(new TransportError('err',403))).toContain('权限')
    expect(scheduleError(new Error('network'),true)).toContain('未确认')
  })
})
