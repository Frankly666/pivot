import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { CapabilityView } from '../src/contracts/capabilities'
import type { WorkerTemplateDto, WorkerTemplateWrite } from '../src/contracts/workerTemplates'
import type { KernelTransport } from '../src/lib/transport'
import WorkerTemplatesPane from '../src/features/settings/WorkerTemplatesPane'
import { TemplateAssignPicker } from '../src/features/mission/TemplateAssignPicker'
import { ComposerTemplateMenu, getTemplateMentionOptions } from '../src/features/mission/ComposerTemplateMenu'
import { TaskFlow } from '../src/features/mission/TaskFlow'
import { SETTINGS_PANES } from '../src/registry/settings'
import { fire, mount, type } from './interactionHarness'
import { sameSubmission } from '../src/lib/submissions'

const builtinCoder: WorkerTemplateDto = {
  slug: 'coder',
  name: '写代码',
  summary: '在隔离工作区实现改动并跑测试',
  when_to_use: '改代码或修缺陷时使用',
  instructions: '先读后改并运行测试。',
  equipment: ['skill:code-change--code-change'],
  inherit_global_auto_attach: false,
  access_tier: 'worktree',
  executor: null,
  model: null,
  effort: null,
  timeout_s: null,
  handoff: { review_template: 'mr-reviewer', auto_rework_on_findings: true, max_review_rounds: 2 },
  enabled: true,
  builtin: true,
  customized: false,
  updated_at: null,
  instructions_sha256: 'abc',
  readiness: {
    ready: false,
    issues: ['缺少能力 skill:code-change--code-change，请先安装。'],
    missing_capabilities: ['skill:code-change--code-change'],
    missing_env_keys: [],
  },
}

const builtinReviewer: WorkerTemplateDto = {
  slug: 'mr-reviewer',
  name: '检查 MR',
  summary: '只读审查代码变更',
  when_to_use: '审查 MR diff 时使用',
  instructions: '输出阻塞问题与结论。',
  equipment: [],
  inherit_global_auto_attach: false,
  access_tier: 'readonly',
  executor: 'codex',
  model: null,
  effort: 'high',
  timeout_s: null,
  handoff: null,
  enabled: true,
  builtin: true,
  customized: false,
  updated_at: null,
  instructions_sha256: 'def',
  readiness: { ready: true, issues: [], missing_capabilities: [], missing_env_keys: [] },
}

const sampleCap: CapabilityView = {
  kind: 'skill',
  slug: 'lint-helper',
  name: 'Lint 助手',
  summary: '检查规范',
  category: 'quality',
  access_tier: 'readonly',
  executors: ['claude-code'],
  requires: [],
  auto_attach: true,
  enabled: true,
  sha256: '123',
  source: 'user',
  env_keys: [],
  executable: false,
}

describe('Worker templates UI (ADR-0007 Phase 3)', () => {
  let cleanups: (() => void)[] = []
  afterEach(() => {
    for (const cleanup of cleanups) cleanup()
    cleanups = []
  })

  it('registers WorkerTemplatesPane in settings registry', () => {
    const entry = SETTINGS_PANES.find((item) => item.id === 'worker-templates')
    expect(entry).toBeDefined()
    expect(entry?.title).toBe('Worker 模板')
  })

  it('supports listing, readiness display, toggling, creating, resetting, and deleting templates', async () => {
    let rows: WorkerTemplateDto[] = [builtinCoder, builtinReviewer]
    const api = {
      workerTemplates: vi.fn(async () => rows),
      capabilities: vi.fn(async () => [sampleCap]),
      patchWorkerTemplate: vi.fn(async (slug: string, body: { enabled?: boolean }) => {
        rows = rows.map((row) => row.slug === slug ? { ...row, ...body, customized: row.builtin } : row)
        return rows.find((row) => row.slug === slug)!
      }),
      saveWorkerTemplate: vi.fn(async (slug: string, body: WorkerTemplateWrite) => {
        const next: WorkerTemplateDto = {
          ...builtinReviewer,
          ...body,
          slug,
          summary: body.summary ?? '',
          when_to_use: body.when_to_use ?? '',
          equipment: body.equipment ?? [],
          inherit_global_auto_attach: body.inherit_global_auto_attach ?? false,
          access_tier: body.access_tier ?? 'readonly',
          enabled: body.enabled ?? true,
          builtin: slug === 'coder' || slug === 'mr-reviewer',
          customized: slug === 'coder' || slug === 'mr-reviewer',
          updated_at: '2026-12-30T04:00:00Z',
          instructions_sha256: 'new',
          readiness: { ready: true, issues: [], missing_capabilities: [], missing_env_keys: [] },
        }
        rows = rows.some((r) => r.slug === slug) ? rows.map((r) => r.slug === slug ? next : r) : [...rows, next]
        return next
      }),
      resetWorkerTemplate: vi.fn(async (slug: string) => {
        rows = rows.map((r) => r.slug === slug ? builtinCoder : r)
        return builtinCoder
      }),
      deleteWorkerTemplate: vi.fn(async (slug: string) => {
        rows = rows.filter((r) => r.slug !== slug)
        return { slug, deleted: true }
      }),
    } as unknown as KernelTransport & Record<string, ReturnType<typeof vi.fn>>

    const { host, unmount } = await mount(<WorkerTemplatesPane transport={api} />)
    cleanups.push(unmount)
    await new Promise((resolve) => setTimeout(resolve, 20))

    expect(host.textContent).toContain('写代码')
    expect(host.textContent).toContain('检查 MR')
    expect(host.textContent).toContain('缺少能力 skill:code-change--code-change')

    // Toggle built-in enable switch
    const toggle = host.querySelector('button[aria-label="写代码 启用"]')!
    await fire(toggle, 'click')
    expect(api.patchWorkerTemplate).toHaveBeenCalledWith('coder', { enabled: false })

    // Reset customized built-in back to default
    const resetBtn = host.querySelector('button[aria-label="恢复默认 写代码"]')!
    await fire(resetBtn, 'click')
    expect(api.resetWorkerTemplate).toHaveBeenCalledWith('coder')

    // Create custom template with whitelist capability
    const newBtn = host.querySelectorAll('button').find((b) => b.textContent.includes('新建模板'))!
    await fire(newBtn, 'click')
    const nameInput = host.querySelector('input[placeholder="如：检查 MR"]')!
    const slugInput = host.querySelector('input[placeholder="如：mr-reviewer"]')!
    const instInput = host.querySelector('textarea')!
    const capCheck = host.querySelectorAll('input[type="checkbox"]').find((cb) => cb.parentNode?.textContent.includes('Lint 助手'))!
    await type(nameInput, 'Bug 排障')
    await type(slugInput, 'bug-triage')
    await type(instInput, '只读定位故障根因。')
    await fire(capCheck, 'click')
    const form = host.querySelector('.cap-form')!
    await fire(form, 'submit')
    expect(api.saveWorkerTemplate).toHaveBeenCalledWith('bug-triage', expect.objectContaining({
      name: 'Bug 排障',
      equipment: ['skill:lint-helper'],
      inherit_global_auto_attach: false,
    }))

    // Delete custom template via inline confirm
    const delBtn = host.querySelector('button[aria-label="删除 Bug 排障"]')!
    await fire(delBtn, 'click')
    const confirmBtn = host.querySelectorAll('button').find((b) => b.textContent.includes('确认删除'))!
    await fire(confirmBtn, 'click')
    expect(api.deleteWorkerTemplate).toHaveBeenCalledWith('bug-triage')
  })

  it('renders TemplateAssignPicker, filters @mentions, and compares worker_template in submissions', () => {
    const idleHtml = renderToStaticMarkup(
      <TemplateAssignPicker value="" templates={[builtinCoder, builtinReviewer]} onChange={vi.fn()} />,
    )
    expect(idleHtml).toContain('data-template-assign-trigger')
    expect(idleHtml).toContain('模板')

    const pickedHtml = renderToStaticMarkup(
      <TemplateAssignPicker value="mr-reviewer" templates={[builtinCoder, builtinReviewer]} onChange={vi.fn()} />,
    )
    expect(pickedHtml).toContain('检查 MR')
    expect(pickedHtml).toContain('选择模板：检查 MR')

    expect(getTemplateMentionOptions('@', [builtinCoder, builtinReviewer]).map((t) => t.slug)).toEqual(['coder', 'mr-reviewer'])
    expect(getTemplateMentionOptions('@mr', [builtinCoder, builtinReviewer]).map((t) => t.slug)).toEqual(['mr-reviewer'])
    expect(getTemplateMentionOptions('@写', [builtinCoder, builtinReviewer]).map((t) => t.slug)).toEqual(['coder'])
    expect(getTemplateMentionOptions('email a@b.com', [builtinCoder, builtinReviewer])).toEqual([])
    expect(getTemplateMentionOptions('@coder hello', [builtinCoder, builtinReviewer])).toEqual([])

    const menuHtml = renderToStaticMarkup(
      <ComposerTemplateMenu options={[builtinReviewer]} activeIndex={0} onHover={vi.fn()} onSelect={vi.fn()} />,
    )
    expect(menuHtml).toContain('@mr-reviewer')
    expect(menuHtml).toContain('检查 MR')

    const base = { client_message_id: 'c1', text: 'hi', task_ref: null, attachments: [] }
    expect(sameSubmission({ ...base, worker_template: 'coder' }, { ...base, worker_template: 'mr-reviewer' })).toBe(false)
    expect(sameSubmission({ ...base, worker_template: 'coder' }, { ...base, worker_template: 'coder' })).toBe(true)
  })

  it('renders template badge on TaskFlow events', () => {
    const html = renderToStaticMarkup(
      <TaskFlow
        item={{
          id: 'tsk_1', session_id: 'user:primary', state: 'working', plugin: 'code-change',
          access: 'worktree', repo: 'demo', priority: 2, goal: '实现功能', latest_result: null,
          blocker: null, next_action: null, artifacts: [], iteration: 1, parent_task_id: null,
          after_task_id: null, created_at: '2026-12-30T03:00:00Z', updated_at: '2026-12-30T03:01:00Z',
        }}
        events={[{
          id: 'evt_1', kind: 'job_leased', summary: 'Worker local 已领取任务', actor: 'wrk_1',
          job_id: 'job_1', step_id: 'review-1', role_label: '检查 MR',
          template_slug: 'mr-reviewer', template_name: '检查 MR',
          occurred_at: '2026-12-30T03:01:00Z',
        }]}
        walkers={[]}
        workers={[{ id: 'wrk_1', name: '本机', labels: {}, capacity: 1, revoked: false, paused: false, last_seen_at: '2026-12-30T03:01:00Z' }]}
        gates={[]}
        connected
      />,
    )
    expect(html).toContain('data-template-badge="mr-reviewer"')
    expect(html).toContain('模板 · 检查 MR')
  })
})
