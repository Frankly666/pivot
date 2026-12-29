/** Static seed dataset for the dev-only `?demo=1` interactive sandbox. */
const ago = (mins: number) => new Date(Date.now() - mins * 60_000).toISOString()
const nowIso = () => new Date().toISOString()

export function createDemoSeed() {
  const messages: Array<Record<string, unknown>> = [
    {
      id: 'msg-1', session_id: 'user:primary', channel: 'web', client_message_id: 'cm-1',
      role: 'user', text: '把 Super Agent 改为底部冲击波唤起的居中舞台，并把全部 13 期微动效规范落实到每个交互里。',
      blocks: [], status: 'done', turn_id: 'turn-1', created_at: ago(16),
    },
    {
      id: 'msg-2', session_id: 'user:primary', channel: 'web', client_message_id: 'cm-2',
      role: 'assistant',
      text: '已拆分后台任务并同步更新全部 13 项动效与交互细节：\n\n- **PIV-128**（审批门禁）：6 层冷银微光谱冲击波 + 居中舞台 FLIP 连续生长。\n- **PIV-130**（执行中）：卡片归档 36/18/9px 碎块物理引擎与邻卡推开补位。\n\n> 两项后台任务已经进入实时进度跟踪，审批结论会就地刷新。\n\n| 任务 | 状态 | 最新进度 |\n| --- | --- | --- |\n| PIV-128 | 待审批 | 等待门禁确认 |\n| PIV-130 | 执行中 | 正在整理产物 |\n\n```ts\nconst phases = [\n  \'understand\',\n  \'retrieve\',\n  \'decide\',\n  \'dispatch\',\n  \'execute\',\n  \'review\',\n  \'report\',\n  \'settle\',\n  \'refresh\',\n  \'notify\',\n  \'archive\',\n  \'audit\',\n  \'complete\',\n  \'idle\',\n  \'retry\',\n  \'recover\',\n  \'resume\',\n  \'verify\',\n  \'publish\',\n  \'close\',\n  \'record\',\n  \'observe\',\n  \'route\',\n  \'done\',\n]\n```',
      blocks: [{ kind: 'task_ref', task_id: 'PIV-128' }, { kind: 'task_ref', task_id: 'PIV-130' }, { kind: 'reasoning', text: '核对连续性参数与两项后台任务的真实状态，再将审批门禁和产物进度放回当前回合。', duration_ms: 3600 }],
      status: 'done', turn_id: 'turn-1', created_at: ago(15),
    },
  ]

  const tasks: Array<Record<string, unknown>> = [
    {
      id: 'PIV-128', session_id: 'user:primary', state: 'waiting', plugin: 'code-worker', access: 'worktree', repo: 'pivot-calibre', priority: 0,
      goal: '落地 6 层冷银物理冲击波与居中 Super Agent 舞台连续形变',
      latest_result: '等待你审批 `ShockwaveLayer.tsx` 与 `BoardDock.tsx` 的居中舞台 FLIP 连续性编舞。',
      blocker: '确认冲击波与输入框同步展开，正文过半淡入',
      next_action: '点击卡片体验 015 连续展开，或悬停右下角归档体验 014 碎块物理消散',
      artifacts: [], iteration: 2, parent_task_id: null, after_task_id: null, created_at: ago(42), updated_at: ago(3), created_by_turn: 'turn-1',
      model_policy: { model: 'hy4std', executor: 'codex' },
      active_job: { job_id: 'job-128', job_state: 'waiting', worker_id: 'wk-local', worker_name: 'mac-studio-01', executor: 'codex', started_at: ago(14), completed_at: null, attempts: 1, fencing_token: 3 },
    },
    {
      id: 'PIV-131', session_id: 'user:primary', state: 'waiting', plugin: 'code-worker', access: 'worktree', repo: 'pivot-calibre', priority: 1,
      goal: '收紧移动端底栏为 3 项悬浮胶囊并统一先伸展再落位滑块',
      latest_result: '已统一设置模式、任务抽屉、移动底栏与定时筛选器滑块曲线。',
      blocker: '确认「更多」菜单默认首项排序',
      next_action: '点击「答复」体验居中门禁弹窗与快捷胶囊填入',
      artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null, created_at: ago(30), updated_at: ago(7),
      model_policy: { model: 'hy4std', executor: 'claude' }, active_job: null,
    },
    {
      id: 'PIV-130', session_id: 'user:primary', state: 'working', plugin: 'code-worker', access: 'worktree', repo: 'pivot-calibre', priority: 1,
      goal: '构建卡片归档 36/18/9px 物理碎块引擎与邻卡推开补位',
      latest_result: null, blocker: null, next_action: '重力 2300px/s² · 42% 反弹 · 5 秒圆环撤销 Toast',
      progress_summary: '悬停卡片点右下角归档图标即可实测碎块物理离场与下方卡片平滑补位。',
      artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null, created_at: ago(22), updated_at: ago(1), created_by_turn: 'turn-1',
      model_policy: { model: 'hy4flash', executor: 'codex' },
      active_job: { job_id: 'job-130', job_state: 'running', worker_id: 'wk-local', worker_name: 'mac-studio-01', executor: 'codex', started_at: ago(6), completed_at: null, attempts: 1, fencing_token: 2 },
    },
    {
      id: 'PIV-132', session_id: 'user:primary', state: 'working', plugin: 'visual-auditor', access: 'readonly', repo: 'pivot-calibre', priority: 2,
      goal: '接入安全三角区悬浮卡片与拖拽排序 10px×0.7ⁿ 波纹避让',
      latest_result: null, blocker: null, next_action: '拖动任意列头体验波纹避让与中心展开插入线',
      progress_summary: '斜向移入卡片结论浮层时，安全三角区保持稳定不误触关闭。',
      artifacts: [], iteration: 1, parent_task_id: null, after_task_id: null, created_at: ago(19), updated_at: ago(2),
      model_policy: { model: 'hy4flash', executor: 'claude' },
      active_job: { job_id: 'job-132', job_state: 'running', worker_id: 'wk-local', worker_name: 'mac-studio-01', executor: 'claude', started_at: ago(4), completed_at: null, attempts: 1, fencing_token: 1 },
    },
    {
      id: 'PIV-125', session_id: 'user:primary', state: 'done', plugin: 'code-worker', access: 'worktree', repo: 'pivot-calibre', priority: 2,
      goal: '全项目统一 06 交扣无限环品牌标识与暗黑石墨底块极性',
      latest_result: 'AppRail、Super Agent、骨架屏与卡片模型标已 100% 统一为 06 交扣无限环，移除全部卡通小蓝头像。',
      blocker: null, next_action: null,
      artifacts: [{ kind: 'report', uri: 'artifact://icon-audit', sha256: 'abc123', title: '品牌与微动效验收报告.md', size: 2840 }],
      iteration: 1, parent_task_id: null, after_task_id: null, created_at: ago(90), updated_at: ago(28),
      model_policy: { model: 'hy4std', executor: 'claude' }, active_job: null,
    },
  ]

  const gates: Array<Record<string, unknown>> = [
    {
      id: 'gate-128', session_id: 'user:primary', task_id: 'PIV-128', kind: 'approval',
      payload: { summary: '确认启用 6 层冷银微光谱冲击波（110ms 领跑）与居中 Super Agent 对话舞台 FLIP 连续生长。', suggestions: ['批准并合并', '保留 110ms 领跑节奏'] },
      state: 'open', expires_at: null, resolved_by: null, created_at: ago(3),
    },
    {
      id: 'gate-131', session_id: 'user:primary', task_id: 'PIV-131', kind: 'clarify',
      payload: { question: '移动端底栏精简为「工作 / 对话 / 更多」三项后，「插件」与「定时任务」是否默认置顶于「更多」菜单？', suggestions: ['按插件、定时任务顺序置顶', '把设置放在最上方'] },
      state: 'open', expires_at: null, resolved_by: null, created_at: ago(7),
    },
  ]

  const workers = [{
    id: 'wk-local', name: 'mac-studio-01',
    labels: { arch: 'arm64', os: 'macos', coordinator_v1: true, 'executor:codex': '1.2.0', 'executor:claude-code': '1.0.4' },
    capacity: 4, revoked: false, paused: false, last_seen_at: nowIso(),
  }]

  const plugins = [
    { name: 'code-worker', version: '2.4.0', summary: '在隔离 worktree 中完成代码修改、单测与回归验收', when_to_use: '需要修改仓库代码并验证测试', requires: ['git', 'node'], access: 'worktree', executor: 'codex', outputs: ['git-diff', 'report'], renderer: 'markdown' },
    { name: 'visual-auditor', version: '1.3.2', summary: '自动化截图对比度校验与无障碍触控热区检查', when_to_use: '前端样式发版前验收', requires: ['chrome'], access: 'readonly', executor: 'claude', outputs: ['report'], renderer: 'markdown' },
  ]

  const dailyThreads = [
    { id: 'thr-1', title: 'Pivot 13 期微动效与连续性评审', updated_at: ago(5) },
    { id: 'thr-2', title: '移动端三项悬浮胶囊与居中门禁细节', updated_at: ago(95) },
  ]

  const dailyMessages = [
    { id: 'dm-1', session_id: 'thr-1', channel: 'daily', client_message_id: 'dcm-1', role: 'user', text: '整理一下本次落地的核心动效参数对照表，方便团队直接验收。', blocks: [], status: 'done', turn_id: 'dturn-1', created_at: ago(6) },
    {
      id: 'dm-2', session_id: 'thr-1', channel: 'daily', client_message_id: 'dcm-2', role: 'assistant',
      text: '以下是本次 **Pivot · Calibre** 已上线的核心微物理动效参数表：\n\n| 模块 | 曲线 / 物理参数 | 触发体验 |\n| --- | --- | --- |\n| 013 物理冲击波 | `560ms · 4 层冷银光谱 · ±8% 色散` | 底部胶囊点 `∞ / ↗ / ⌘J / Enter` |\n| 014 卡片碎块离场 | `70ms 冲击 · 36/18/9px · 2300px/s² · 42% 反弹` | 卡片归档 / 删除本地待办 |\n| 015 交互连续性 | `cubic-bezier(.32, .72, 0, 1) · 过半淡入` | 点击卡片→抽屉、底栏→居中舞台、滑块先伸展再落位 |\n| 005 拖拽动态避让 | `10px × 0.7ⁿ · 24ms × n` | 拖动看板列头重新排序 |\n\n```css\n:root[data-material] {\n  --p2-ease-strong-out: cubic-bezier(0.32, 0.72, 0, 1);\n  corner-shape: superellipse(1.25);\n}\n```',
      blocks: [{ kind: 'reasoning', text: '核对 13 期规范每一项参数与代码实现：001 拟物按键、002 安全三角区、004 超椭圆、005 拖拽避让、007 排版、011 缓动、012 点阵气泡、013 冲击波、014 碎块物理、015 连续性、016 Toast/通知、017 等待态。', duration_ms: 2800 }],
      status: 'done', turn_id: 'dturn-1', created_at: ago(5),
    },
    { id: 'dm-3', session_id: 'thr-1', channel: 'daily', client_message_id: 'dcm-3', role: 'user', text: '再核对一下桌面代码块和全局舞台的遮挡关系。', blocks: [], status: 'done', turn_id: 'dturn-2', created_at: ago(4) },
    {
      id: 'dm-4', session_id: 'thr-1', channel: 'daily', client_message_id: 'dcm-4', role: 'assistant',
      text: '桌面折叠代码块现在保留约 12–13 行预览，底部渐隐与「展开全部」按钮一起落在输入卡上方的安全区。全局舞台的回到最新胶囊也下移到输入器上缘，正文和代码预览都不会被盖住。',
      blocks: [{ kind: 'reasoning', text: '在 1440×900 舞台中复核代码预览、输入器和回到最新胶囊的垂直安全间距。', duration_ms: 1900 }],
      status: 'done', turn_id: 'dturn-2', created_at: ago(3),
    },
    { id: 'dm-5', session_id: 'thr-1', channel: 'daily', client_message_id: 'dcm-5', role: 'user', text: '最后给出移动端验收时最容易漏掉的三项。', blocks: [], status: 'done', turn_id: 'dturn-3', created_at: ago(2) },
    {
      id: 'dm-6', session_id: 'thr-1', channel: 'daily', client_message_id: 'dcm-6', role: 'assistant',
      text: '移动端建议重点看三项：触控热区保持 44×44px，减弱动效同时响应系统偏好和应用开关，横向表格右侧保留足够内距并可自然滚动。',
      blocks: [{ kind: 'reasoning', text: '按窄屏触控、动效偏好和表格横向滚动三条红线整理最终验收清单。', duration_ms: 1200 }],
      status: 'done', turn_id: 'dturn-3', created_at: ago(1),
    },
  ]

  const dailyMessages2 = [
    { id: 'dm-2-1', session_id: 'thr-2', channel: 'daily', client_message_id: 'dcm-2-1', role: 'user', text: '移动端底部为什么最终精简到 3 项，而不是 5 项？', blocks: [], status: 'done', turn_id: 'dturn-2', created_at: ago(98) },
    {
      id: 'dm-2-2', session_id: 'thr-2', channel: 'daily', client_message_id: 'dcm-2-2', role: 'assistant',
      text: '在 `390px` 宽度下，将悬浮胶囊底栏收紧为 **工作 / 对话 / 更多** 3 项带来三项直接收益：\n\n1. 每枚点击热区 ≥ `44×44px`，单手拇指无需跨屏；\n2. 胶囊滑块拥有充足的水平滑动行程，「先伸展再落位」的物理质感更从容；\n3. 门禁弹窗与搜索框居中弹出时，底部留白清爽不显拥挤。',
      blocks: [{ kind: 'reasoning', text: '对比 3 项与 5 项胶囊在 390px 屏宽下的触控热区、文字呼吸感及安全区留白。', duration_ms: 1450 }],
      status: 'done', turn_id: 'dturn-2', created_at: ago(95),
    },
  ]

  const capabilities = [
    {
      kind: 'skill', slug: 'ui-motion-audit', name: 'UI 动效与对比度巡检', summary: '按 WCAG AA 与 GPU 合成属性规范检查前端改动。',
      category: 'quality', access_tier: 'readonly', executors: ['codex', 'claude'], requires: ['node'], enabled: true, auto_attach: true,
      env_keys: [], missing_env_keys: [], executable: false, sha256: 'cap-sha-1', source: 'user',
    },
    {
      kind: 'skill', slug: 'release-checklist', name: '发布前检查清单', summary: '自动汇总构建体积、单测与未解决阻塞项。',
      category: 'release', access_tier: 'readonly', executors: ['codex'], requires: ['git'], enabled: true, auto_attach: false,
      env_keys: [], missing_env_keys: [], executable: false, sha256: 'cap-sha-2', source: 'builtin',
    },
    {
      kind: 'mcp', slug: 'repo-search', name: '代码库索引服务', summary: '为执行器提供只读语义检索与文件引用查询。',
      category: 'tools', access_tier: 'readonly', executors: ['codex', 'claude'], requires: [], enabled: true, auto_attach: false,
      env_keys: [], missing_env_keys: [], executable: false, sha256: 'cap-sha-3', source: 'user',
    },
  ]

  const capabilityCatalog = [
    {
      kind: 'skill', slug: 'release-checklist', name: '发布前检查清单', summary: '自动汇总构建体积、单测与未解决阻塞项。',
      category: 'release', access_tier: 'readonly', executors: ['codex'], requires: ['git'], enabled: true, auto_attach: false,
      env_keys: [], missing_env_keys: [], executable: false, installed: true, sha256: 'cap-sha-2', source: 'builtin', content: '# 发布前检查\n\n- 确认 typecheck 与 vitest 通过',
    },
    {
      kind: 'skill', slug: 'perf-budget', name: '构建体积预算校验', summary: '检查入口 CSS / JS 与懒加载分包的 gzip 预算。',
      category: 'quality', access_tier: 'readonly', executors: ['codex', 'claude'], requires: ['node'], enabled: false, auto_attach: false,
      env_keys: [], missing_env_keys: [], executable: false, installed: false, sha256: 'cap-sha-4', source: 'builtin', content: '# 体积预算校验\n\n- 核对 CSS 与 JS 产物体积',
    },
  ]

  const hostPlugins = {
    plugins: [
      { name: 'mission-board', requires: ['kernel'], provides: ['board', 'gates', 'tasks'] },
      { name: 'daily-chat', requires: ['kernel', 'settings'], provides: ['daily', 'threads'] },
      { name: 'schedules', requires: ['kernel'], provides: ['scheduler', 'notifications'] },
    ],
    extensions: [
      {
        id: 'calibre-telemetry', name: 'Calibre 质量哨兵', version: '1.2.0',
        description: '只读记录页面渲染异常与动效帧率基准。',
        enabled: true, has_backend: true, has_frontend: true,
        config_schema: [{ key: 'strict_wcag', type: 'bool', label: '严格 AA 对比度提示', default: true, description: '检测到低于 4.5:1 时输出提示。' }],
        config: { strict_wcag: true },
      },
    ],
    diagnostics: [],
    services: ['transport', 'event-bus', 'capability-store'],
    events: ['task.updated', 'gate.opened'],
    waterfalls: [],
  }

  const executorProfiles = {
    known_classes: ['codex', 'claude'],
    profiles: {
      codex: { model: 'hy4std', fallback_model: 'hy4flash', allowed_access: ['readonly', 'worktree'], max_concurrent: 3, timeout_s: 900, effort: 'high', heartbeat_interval_s: 15, enabled: true, updated_at: ago(12) },
      claude: { model: 'hy4std', fallback_model: 'hy4flash', allowed_access: ['readonly', 'worktree'], max_concurrent: 2, timeout_s: 900, effort: 'medium', heartbeat_interval_s: 15, enabled: true, updated_at: ago(25) },
    },
  }

  const schedules = {
    server_now: nowIso(),
    items: [{
      id: 'sch-1', version: 1, state: 'active', next_run_at: new Date(Date.now() + 8 * 3600_000).toISOString(), unread_count: 1,
      draft: { title: '每日凌晨对比度与动效回归巡检', kind: 'inspect', body: '检查夜间构建的 UI 回归状态并提醒异常项。', timezone: 'Asia/Shanghai', schedule: { type: 'daily', at: '09:00' }, repo: 'pivot-calibre', watch: 'failed' },
      last_run: { id: 'run-1', trigger: 'scheduled', status: 'unchanged', scheduled_at: ago(720), ran_at: ago(720), summary: '90/90 测试通过，0 处横向溢出，全部动效门禁通过', task_ids: ['PIV-130'], notified: false },
    }],
  }

  return { messages, tasks, gates, workers, plugins, dailyThreads, dailyMessages, dailyMessages2, capabilities, capabilityCatalog, hostPlugins, executorProfiles, schedules, ago, nowIso }
}
