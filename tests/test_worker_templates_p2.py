"""ADR-0007 routing, transactional review cycles and Worker adapters."""
import hashlib
import tomllib
from dataclasses import replace
from functools import partial
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_app import AppSettings, create_app
from pivot_app.api.contracts import EventView
from pivot_app.blobs import verified_blob
from pivot_app.coordinator import Work, context
from pivot_app.decision import Dispatch, parse_decision
from pivot_app.plugin import PluginRegistry
from pivot_app.prompt import build_router_prompt, template_catalog_lines
from pivot_app.turns import make_plan
from pivot_app.worker_templates import requested_template, upsert_worker_template
from pivot_cloud.auth import Device, grant
from pivot_ledger import Ledger, LedgerError, TaskSpec, WorkerEventKind, schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.jobs import spawn
from pivot_ledger.messages import request_hash
from pivot_ledger.template_runtime import advance_template, blocking_findings
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import canonical_json, sha256_text
from pivot_ledger.views import _orm_task_result, events_after, get_task
from pivot_ledger.worker_templates import WORKER_TEMPLATE_NS, builtin_worker_template
from pivot_worker.acp_executor import AcpExecutor, BUILTIN_ACP_SPECS
from pivot_worker.cli_adapters import CodexExecutor, CursorExecutor, PiExecutor, materialize_codex_config
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.skill_context import compose_goal_context, describe_template
from pivot_worker.workspace import materialize_equipment_skills
from tests.test_kernel_hardening import _ev

ROOT = Path(__file__).resolve().parents[1]
PIN = {'key': 'sample', 'base_sha': 'a' * 40}
PROJECT = dict(project_key=PIN['key'], repo_pin=PIN)
ITEM = dict(step_id='first', role_label='执行', goal='修复错误')
BLOCKED = '已核对输入边界，发现差异。\n阻塞问题：遗漏空列表。\n结论：需要返工'
PASS = '已检查边界用例，结果一致。\n阻塞问题：无\n结论：通过'


@pytest.fixture
def ledger(database, tmp_path):
    store = Ledger(database, verify_blob=partial(verified_blob, tmp_path))
    try:
        yield store
    finally:
        store.dispose()


def _message(ledger, text='检查改动', mid='m1', **kwargs):
    return ledger.accept_message('user:primary', mid, text, channel='web', **kwargs)


def _plan(ledger, message, plugin='research', **options):
    row = Dispatch(plugin=plugin, title='检查', goal='检查改动', **options)
    return make_plan(message.turn_id, 'test', 1, row, PluginRegistry([ROOT / 'plugins']), ledger=ledger, message=message)


def test_idempotency_and_block(ledger):
    original = sha256_text(canonical_json(dict(text='检查改动', task_ref=None, attachments=[])))
    assert request_hash('检查改动', None, [], worker_template=None) == original
    assert request_hash('检查改动', None, [], worker_template='coder') != original
    m = _message(ledger, worker_template='coder')
    assert {'kind': 'worker_template', 'slug': 'coder'} in m.blocks
    assert _message(ledger, worker_template='coder').id == m.id
    for slug in (None, 'mr-reviewer'):
        with pytest.raises(LedgerError, match='client_message_id'):
            _message(ledger, worker_template=slug)
    for slug in ('', 'x', 'A/B'):
        with pytest.raises(LedgerError, match='模板标识'):
            _message(ledger, mid='bad', worker_template=slug)


def test_cloud_rejects_selection(database):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), cloud_origin='https://public.pivot.test',
                       terminal_cookie='x' * 40, coding_projects={}, terminal_enabled=False, model_console_mode='', model_console_url='')
    app = create_app(settings)
    device = Device('test', 'test', monotonic() + 300)

    async def owner(scope, receive, send):
        await app(grant(scope, device), receive, send)

    with TestClient(owner, base_url=settings.cloud_origin, headers={'Origin': settings.cloud_origin}) as client:
        data = dict(client_message_id='m', text='检查', worker_template='coder')
        response = client.post('/api/v1/user/messages', json=data)
        assert response.status_code == 403 and '模板' in response.text


def test_leading_name_or_slug_with_boundary_and_precedence(ledger):
    upsert_worker_template(ledger, 'short', dict(name='检查', instructions='核查'))
    for i, (text, expected) in enumerate([(' @coder 改', 'coder'), ('@写代码', 'coder'), ('@mr-reviewer 核对', 'mr-reviewer'),
                                         ('@检查 MR 请帮我', 'mr-reviewer'), ('@检查 其他', 'short'), ('a@b.com', None),
                                         ('请 @coder 改', None), ('@coder-x 未匹配', None), ('@写代码吧', None)]):
        assert requested_template(ledger, _message(ledger, text, str(i))) == expected
    assert requested_template(ledger, _message(ledger, '@coder 改', worker_template='short')) == 'short'


def test_prompt_and_model_dispatch(ledger):
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'hidden', {'enabled': False})
    system, _ = build_router_prompt(agent_dir=ROOT / 'agent', catalog_lines=[], preferences={}, current_text='审查',
                                    projection=ledger.project('s'), template_lines=template_catalog_lines(ledger))
    assert '## Worker 模板预设' in system and '自动接力:mr-reviewer' in system
    assert '- coder (写代码, worktree)' in system and 'hidden' not in system
    d = parse_decision('{"kind":"dispatch","plugin":"research","template":"mr-reviewer","title":"审查","goal":"检查"}')
    spec = _plan(ledger, _message(ledger), template=d.template).effects[0].task
    assert spec.template == 'mr-reviewer' and not spec.explicit_template


def test_explicit_shell_and_errors(ledger):
    m = _message(ledger, '@检查 MR 审查', worker_template='coder', **PROJECT)
    spec = _plan(ledger, m, template='missing').effects[0].task
    assert (spec.plugin, spec.access, spec.template, spec.repo_pin) == ('code-change', 'worktree', 'coder', PIN)
    review = _plan(ledger, _message(ledger, '@检查 MR 审查', 'review'), 'code-change').effects[0].task
    assert (review.plugin, review.access, review.template) == ('research', 'readonly', 'mr-reviewer')
    no_pin = _plan(ledger, _message(ledger, '@coder 修改', 'pin'))
    assert no_pin.failed and no_pin.failure_kind == 'config' and '编程项目' in no_pin.reply
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'coder', dict(enabled=False))
    for slug in ('missing', 'coder'):
        bad = _plan(ledger, _message(ledger, mid=slug, worker_template=slug))
        assert bad.failed and bad.failure_kind == 'config' and slug in bad.reply and not bad.effects
        with pytest.raises(ValueError, match='不存在或已停用'):
            _plan(ledger, _message(ledger, mid='model' + slug), template=slug)


def test_request_template_profile_and_task_defaults(ledger):
    ledger.remember('pref', 'model.worker', 'pref/model')
    profile = dict(enabled=True, allowed_access=['readonly'], model='profile/model', effort='medium', timeout_s=345)
    ledger.upsert_setting('executor', 'codex', profile)
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'mr-reviewer', dict(executor='codex', model='tpl/model', effort='high', timeout_s=456))
    for i, opts in enumerate([dict(worker_model='req/model', worker_executor='claude-code'), {}, {}]):
        if i == 2:
            ledger.upsert_setting(WORKER_TEMPLATE_NS, 'mr-reviewer', dict(executor='codex'))
        m = _message(ledger, mid=str(i), worker_template='mr-reviewer', **opts)
        spec = _plan(ledger, m).effects[0].task
        want = [('claude-code', 'req/model', 'high', 456), ('codex', 'tpl/model', 'high', 456),
                ('codex', 'profile/model', 'medium', 345)][i]
        assert (spec.executor, spec.model, spec.effort, spec.timeout_s) == want
        card = ledger.create_task(str(i), spec)
        with ledger._tx() as db:
            task = db.get(S.Task, card.id)
            env = spawn(db, task, ITEM, f'turn{i}', 0).envelope
            assert tuple(env[k] for k in ('executor', 'model', 'effort', 'timeout_s')) == want
            alternate = spawn(db, task, dict(ITEM, executor='claude-code'), f'alt{i}', 0)
            assert alternate.envelope['executor'] == 'claude-code'
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'mr-reviewer', {})
    spec = TaskSpec('审查', '核对', 'research', coordinated=True, template='mr-reviewer', model='base/model', timeout_s=789)
    card = ledger.create_task('default', spec)
    with ledger._tx() as db:
        env = spawn(db, db.get(S.Task, card.id), ITEM, 'default', 0).envelope
        assert env['model'] == 'base/model' and env['timeout_s'] == 789


def _worker(ledger):
    labels = {'coordinator_v1': True, 'executor:claude-code': True, 'executor:codex': True, 'os': 'linux', 'git': True, 'skill_context': True}
    return ledger.enroll(ledger.create_join_code(), 'local', labels, 1).worker_id


def _claim(ledger, worker):
    return ledger.claim_job(worker, 1, pinned_repos={PIN['key']: PIN['base_sha']})


def _coordinate(ledger, action='run', **item):
    wake, = schedule_wakes(ledger)
    turn = wake[2]
    claimed = ledger.claim_turn(turn, 'coordinator')
    card = dict(action=action, jobs=[Work(**{**ITEM, **item}).model_dump()] if action == 'run' else [])
    plan = TurnCommit(turn, 'coordinator', claimed.attempt, '已核对改动', version=claimed.version, card=card)
    return ledger.commit_turn(plan)


def _start(ledger):
    worker = _worker(ledger)
    m = _message(ledger, worker_template='coder', **PROJECT)
    claimed = ledger.claim_turn(m.turn_id, 'test')
    tid, = ledger.commit_turn(_plan(ledger, claimed.message)).task_ids
    _coordinate(ledger, template='mr-reviewer')
    claim = _claim(ledger, worker)
    assert claim.envelope['template']['slug'] == 'coder'
    return worker, tid, claim


def _complete(ledger, worker, claim, tmp_path, text):
    body = text.encode()
    digest = hashlib.sha256(body).hexdigest()
    (tmp_path / digest).write_bytes(body)
    ref = ledger.put_artifact(worker, claim.job_id, digest, 'report', '作业回执', len(body), lease_token=claim.lease_token)
    event = _ev(claim, WorkerEventKind.COMPLETED, 'end_' + claim.job_id, summary=text[:180], artifacts=[ref.model_dump()])
    assert ledger.ingest_event(worker, event).status == 'accepted'
    assert ledger.ingest_event(worker, event).status == 'duplicate'
    return digest


def test_verified_readonly_review_context_badges_and_gate(ledger, tmp_path):
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'mr-reviewer', dict(executor='codex', model='secondary/model'))
    worker, tid, claim = _start(ledger)
    digest = _complete(ledger, worker, claim, tmp_path, '已修改输入校验，测试通过。')
    assert not schedule_wakes(ledger)
    with ledger._tx() as db:
        task, original = db.get(S.Task, tid), db.get(S.Job, claim.job_id)
        assert task.state == 'working' and original.role_label == '写代码'
        assert advance_template(db, task, original).parent_job_id == original.id
        assert len(list(db.scalars(select(S.Job)))) == 2
    review = _claim(ledger, worker)
    env = review.envelope
    assert (env['access'], env['executor'], env['model'], env['template']['slug']) == ('readonly', 'codex', 'secondary/model', 'mr-reviewer')
    assert env['review_target_job_id'] == claim.job_id and env['review_target_template'] == 'coder'
    assert '已修改输入校验' in env['goal'] and env['references'] == [dict(task_id=tid, job_id=claim.job_id, sha256=digest)]
    _, data = context(ledger, SimpleNamespace(task_id=tid, text='', blocks=[], role='wake'))
    assert data['default_template'] == 'coder'
    assert {t['slug'] for t in data['worker_templates']} == {'coder', 'mr-reviewer'}
    assert data['jobs'][0]['template'] == 'mr-reviewer' and data['jobs'][0]['review_round'] == 0
    with ledger.readonly() as db:
        timeline = [e for e in events_after(db, 0) if e.get('job_id') == review.job_id]
        assert timeline and all(e['template_slug'] == 'mr-reviewer' and e['template_name'] == '检查 MR' for e in timeline)
        for view in (get_task(db, tid), _orm_task_result(db, db.get(S.Task, tid))):
            matches = [EventView(**e) for e in view['events'] if e.get('job_id') == review.job_id]
            assert matches and all((e.template_slug, e.template_name) == ('mr-reviewer', '检查 MR') for e in matches)
    _complete(ledger, worker, review, tmp_path, PASS)
    result = _coordinate(ledger, 'done')
    gate, = result.gates
    assert gate['kind'] == 'review' and result.tasks[0]['state'] == 'waiting'
    assert ledger.resolve_gate('accept', gate['id'], 'user', 'accept').task.state == 'done'


@pytest.mark.parametrize('configured,limit', [(2, 2), (12, 3)])
def test_rework_rounds_are_transactional_and_bounded(ledger, tmp_path, configured, limit):
    handoff = dict(review_template='mr-reviewer', auto_rework_on_findings=True, max_review_rounds=configured)
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'coder', dict(handoff=handoff))
    worker, tid, producer = _start(ledger)
    for number in range(limit):
        _complete(ledger, worker, producer, tmp_path, '已修复输入校验，测试通过。')
        reviewer = _claim(ledger, worker)
        assert reviewer.envelope['review_round'] == number and reviewer.envelope['access'] == 'readonly'
        assert reviewer.envelope['review_target_job_id'] == producer.job_id
        _complete(ledger, worker, reviewer, tmp_path, '已核对代码，发现差异。' + '代码说明' * 55 + BLOCKED)
        producer = _claim(ledger, worker)
        assert producer.envelope['parent_job_ids'] == [reviewer.job_id]
        assert producer.envelope['access'] == 'worktree' and producer.envelope['template']['slug'] == 'coder'
        assert producer.envelope['review_round'] == number + 1 and '空列表' in producer.envelope['rework_note']
        assert not schedule_wakes(ledger)
    _complete(ledger, worker, producer, tmp_path, '已修复空列表错误。')
    assert not _claim(ledger, worker).job_id
    with ledger.readonly() as db:
        task = db.get(S.Task, tid)
        assert task.working_state['review_round'] == limit and len(canonical_json(task.working_state).encode()) <= 3000
        assert len(list(db.scalars(select(S.Job)))) == limit * 2 + 1
    with pytest.raises(ValueError, match='轮次上限'):
        _coordinate(ledger, 'run', template='coder', step_id='new')


@pytest.mark.parametrize('review', ['not-found', 'mr-reviewer', 'publish'])
def test_skipped_review_preserves_receipt_and_normal_wake(ledger, tmp_path, review):
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'coder', dict(handoff=dict(review_template=review)))
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'mr-reviewer', dict(enabled=False))
    upsert_worker_template(ledger, 'publish', dict(name='发布', instructions='发布确认的内容', access_tier='external'))
    worker, tid, producer = _start(ledger)
    _complete(ledger, worker, producer, tmp_path, '已修复边界问题。')
    with ledger.readonly() as db:
        job, = db.scalars(select(S.Job))
        assert job.state == 'done'
        assert any('跳过' in e['summary'] for e in get_task(db, tid)['events'])
    assert len(schedule_wakes(ledger)) == 1


def test_manual_tier_and_approval(ledger):
    upsert_worker_template(ledger, 'publish', dict(name='发布', instructions='仅发布已批准内容', access_tier='external'))
    m = _message(ledger, worker_template='publish')
    spec = _plan(ledger, m).effects[0].task
    assert spec.plugin == 'external-publish' and spec.access == 'external'
    tid = ledger.create_task('small', TaskSpec('读', '读', 'research', coordinated=True)).id
    with ledger.readonly() as db:
        for slug in ('publish', 'coder'):
            with pytest.raises(ValueError, match='超出'):
                spawn(db, db.get(S.Task, tid), dict(ITEM, template=slug), 'try', 0)
    ledger.cancel_task('stop', tid, 'user')
    worker = _worker(ledger)
    ledger.create_task('send', spec)
    result = _coordinate(ledger)
    gate, = result.gates
    assert gate['kind'] == 'approval' and not _claim(ledger, worker).job_id
    ledger.resolve_gate('ok', gate['id'], 'user', 'approve')
    job = _claim(ledger, worker)
    assert job.job_id == gate['job_id'] and job.envelope['access'] == 'external'


def test_review_policy_disabled_and_nonblocking_sections(ledger, tmp_path):
    assert not blocking_findings(PASS) and not blocking_findings('阻塞问题：无。\n潜在风险：空列表')
    assert '空列表' in blocking_findings('## 阻塞问题\n- 遗漏空列表。\n## 潜在风险\n无')
    handoff = dict(review_template='mr-reviewer', auto_rework_on_findings=False, max_review_rounds=2)
    ledger.upsert_setting(WORKER_TEMPLATE_NS, 'coder', dict(handoff=handoff))
    worker, _, producer = _start(ledger)
    _complete(ledger, worker, producer, tmp_path, '已修复边界问题。')
    _complete(ledger, worker, _claim(ledger, worker), tmp_path, BLOCKED)
    assert not _claim(ledger, worker).job_id and len(schedule_wakes(ledger)) == 1


def _fetch(_ref):
    return '技能指令：核对每个边界。'.encode()


def _job():
    tpl = builtin_worker_template('mr-reviewer')
    tpl['sha256'] = sha256_text(tpl['instructions'])
    skill = dict(kind='skill', slug='check', sha256=hashlib.sha256(_fetch(None)).hexdigest())
    return dict(template=tpl, goal='核对', access='readonly', equipment=[skill])


def test_injection_and_digest_verification(tmp_path):
    job = _job()
    assert describe_template({}) == describe_template({'template': {}}) == ''
    assert '检查 MR' in describe_template(job) == compose_goal_context(job, None)
    assert materialize_equipment_skills(tmp_path, job['equipment'], _fetch) == ['check']
    block = compose_goal_context(job, tmp_path)
    assert _fetch(None).decode() in block and job['template']['instructions'] in block
    for adapter in (ClaudeCodeExecutor(), CodexExecutor(), PiExecutor(), CursorExecutor(), AcpExecutor(BUILTIN_ACP_SPECS['gemini'])):
        cmd = adapter.build_cmd(job, tmp_path, config_dir=tmp_path)
        goal = Path(cmd[-1]).read_text() if '--goal-file' in cmd else '\n'.join(cmd)
        assert block in goal
    (tmp_path / 'skills/check/SKILL.md').write_text('changed')
    with pytest.raises(ValueError, match='skill digest changed'):
        compose_goal_context(job, tmp_path)
    job['template']['instructions'] += 'changed'
    with pytest.raises(ValueError, match='template digest changed'):
        describe_template(job)


def test_codex_sandbox_and_mcp_toml(tmp_path):
    job = _job()
    servers = {'local-tool': dict(type='stdio', command='node', args=['a"b', 'c\\d'], env={'TOOL_KEY': 'secret-value'}),
               'online': dict(type='http', url='https://example.org/mcp', headers={'AUTH': 'literal-value'})}
    job['equipment'].append(dict(kind='mcp', definition=servers))
    result = materialize_codex_config(tmp_path, equipment=job['equipment'], skill_fetch=_fetch, gateway=('https://example.org', 'gateway-value'))
    assert result == dict(servers=['local-tool', 'online'], skills=['check'], mcp_env_keys=['AUTH', 'TOOL_KEY'])
    assert (tmp_path / 'skills/check/SKILL.md').read_bytes() == _fetch(None)
    raw = (tmp_path / 'config.toml').read_text()
    assert not any(value in raw for value in ('secret-value', 'literal-value', 'gateway-value'))
    cfg = tomllib.loads(raw)['mcp_servers']
    assert cfg['local-tool'] == dict(command='node', args=['a"b', 'c\\d'], env_vars=['TOOL_KEY'])
    assert cfg['online'] == dict(url='https://example.org/mcp', env_http_headers={'AUTH': 'AUTH'})
    adapter = CodexExecutor()
    for access, sandbox in [('readonly', 'read-only'), ('worktree', 'workspace-write')]:
        cmd = adapter.build_cmd(dict(job, access=access), tmp_path, config_dir=tmp_path)
        assert cmd[cmd.index('--sandbox') + 1] == sandbox and compose_goal_context(job, tmp_path) in cmd[-1]
    with pytest.raises(ValueError, match='does not support'):
        adapter.build_cmd(dict(job, access='external'), tmp_path)
    for server in [{'bad.name': {}}, {'http': dict(url='https://name:password@example.org')},
                   {'stdio': dict(command='node', args=['--token', 'literal-value'])}]:
        with pytest.raises(ValueError):
            materialize_codex_config(tmp_path, equipment=[dict(kind='mcp', definition=server)])
