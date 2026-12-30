from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess
from pathlib import Path
from typing import Any, Callable
from pivot_worker.pinned_repo import WorkspaceBindingError, git_local, verified_checkout
MAGPIE_GATEWAY_ENV_KEYS = frozenset({
    'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN',
    'ANTHROPIC_DEFAULT_OPUS_MODEL', 'ANTHROPIC_DEFAULT_SONNET_MODEL',
    'ANTHROPIC_DEFAULT_HAIKU_MODEL', 'ANTHROPIC_SMALL_FAST_MODEL',
    'CLAUDE_CODE_MODEL_CAPABILITIES',
})
DEFAULT_MAGPIE_URL, DEFAULT_MAGPIE_TOKEN = 'http://127.0.0.1:3425', 'magpie'
def _guard(ok, message=''):
    if not ok: raise WorkspaceBindingError(message)
def _run_git(cwd: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(['git', '-C', str(cwd), '-c', 'safe.directory=*', *args], capture_output=True, text=True, timeout=15, check=False)
    return proc.returncode, (proc.stdout or '').strip()
def worktree_for(work_root, job_id):
    return work_root / 'worktrees' / re.sub('[^a-zA-Z0-9_-]+', '-', str(job_id or 'job'))[:48]
def prepare_workspace(job: dict[str, Any], work_root: Path, *, project_root=None, projects=None) -> Path:
    access, job_id = str(job.get('access') or 'readonly'), re.sub('[^a-zA-Z0-9_-]+', '-', str(job.get('job_id') or 'job'))[:48]
    info = job.get('repo') or {}
    if access == 'worktree':
        repo, directory = verified_checkout(project_root, projects or {}, info), worktree_for(work_root, job_id)
        _guard(not directory.exists() and not directory.is_symlink() and directory == directory.resolve(), 'existing worktree requires explicit review')
        directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            git_local(repo, 'worktree', 'add', '--detach', str(directory), info['base_sha'])
            _guard(git_local(directory, 'rev-parse', '--verify', 'HEAD') == info['base_sha'], 'created worktree does not match the pin')
        except (subprocess.SubprocessError, OSError, UnicodeError):
            raise WorkspaceBindingError('could not create the pinned worktree') from None
        return directory
    repo = Path(str(info.get('path'))) if isinstance(info, dict) and info.get('path') else None
    if access == 'readonly' or repo is None or not (repo / '.git').exists():
        ws = work_root / 'scratch' / job_id
        ws.mkdir(parents=True, exist_ok=True)
        return ws
    wt_dir = work_root / 'worktrees' / job_id
    wt_dir.parent.mkdir(parents=True, exist_ok=True)
    if wt_dir.exists(): return wt_dir
    base_ref = str(info.get('base_ref') or 'HEAD')
    base_sha = _run_git(repo, 'rev-parse', '--verify', f'{base_ref}^{{commit}}')[1]
    base_sha = base_sha or _run_git(repo, 'rev-parse', 'HEAD')[1]
    subprocess.run(
        ['git', '-C', str(repo), 'worktree', 'add', '-B', f'pivot/{job_id}', str(wt_dir), base_sha],
        capture_output=True, timeout=30, check=True,
    )
    return wt_dir
def _host_claude_settings() -> dict[str, Any]:
    raw = os.environ.get('CLAUDE_CONFIG_DIR')
    paths = ([Path(raw).expanduser() / 'settings.json'] if raw else []) + [Path.home() / '.claude' / 'settings.json']
    for path in paths:
        try: obj = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError): continue
        if isinstance(obj, dict): return obj
    return {}
def magpie_gateway_env(host_settings: dict[str, Any] | None = None) -> dict[str, str]:
    settings = _host_claude_settings() if host_settings is None else host_settings
    env = settings.get('env') if isinstance(settings, dict) else None
    copied = {k: str(v) for k, v in (env or {}).items() if k in MAGPIE_GATEWAY_ENV_KEYS and v is not None} if isinstance(env, dict) else {}
    current = os.environ.get('ANTHROPIC_BASE_URL') or ''
    is_magpie = current.startswith(('http://127.0.0.1:3425', 'http://localhost:3425'))
    from pivot_worker.config import gateway_defaults
    url, token = gateway_defaults()
    return {
        **copied,
        'ANTHROPIC_BASE_URL': (
            copied.get('ANTHROPIC_BASE_URL') or (current if is_magpie else '')
            or url or DEFAULT_MAGPIE_URL
        ).rstrip('/'),
        'ANTHROPIC_AUTH_TOKEN': (
            copied.get('ANTHROPIC_AUTH_TOKEN')
            or (os.environ.get('ANTHROPIC_AUTH_TOKEN') if is_magpie else '')
            or token or DEFAULT_MAGPIE_TOKEN
        ),
    }
def write_magpie_settings(
    config_root: Path, *, job_model: str | None = None,
    host_settings: dict[str, Any] | None = None,
    gateway: tuple[str, str] | None = None,
) -> Path:
    api_env = magpie_gateway_env(host_settings) if gateway is None else {'ANTHROPIC_BASE_URL': gateway[0], 'ANTHROPIC_AUTH_TOKEN': gateway[1]}
    data: dict[str, Any] = {'env': api_env}
    model = str(job_model or '').strip()
    if '/' in model and not any(ch.isspace() for ch in model): data['model'] = model
    path = config_root / 'settings.json'
    (path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'), path.chmod(384))
    return path
def _write_private(path: Path, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 384)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        (stream.write(data), stream.flush(), os.fsync(stream.fileno()))
    path.chmod(384)
def _materialize_skills(skills_dst: Path, equipment: list[dict[str, Any]], skill_fetch: Callable[[dict[str, Any]], bytes] | None) -> None:
    for ref in equipment:
        if ref.get('kind') != 'skill': continue
        if skill_fetch is None: raise RuntimeError('this Worker cannot fetch skill text')
        slug = str(ref.get('slug') or '')
        if not re.fullmatch('[a-z][a-z0-9-]{1,39}', slug): raise RuntimeError(f'invalid skill slug: {slug!r}')
        data = skill_fetch(ref)
        if hashlib.sha256(data).hexdigest() != ref.get('sha256'): raise RuntimeError(f'skill content digest mismatch: {slug}')
        dst = skills_dst / slug
        (shutil.rmtree(dst, ignore_errors=True), dst.mkdir(parents=True), _write_private(dst / 'SKILL.md', data.decode('utf-8')), dst.chmod(448))
def materialize_equipment_skills(
    config_root: Path, equipment: list[dict[str, Any]],
    skill_fetch: Callable[[dict[str, Any]], bytes] | None = None,
) -> list[str]:
    _materialize_skills(config_root / 'skills', equipment, skill_fetch)
    return [ref['slug'] for ref in equipment if ref.get('kind') == 'skill']


def collect_equipment_mcp(equipment: list[dict[str, Any]]) -> dict[str, Any]:
    servers = {}
    for ref in equipment:
        if ref.get('kind') == 'mcp':
            servers.update(ref.get('definition') or {})
    return servers


def materialize_claude_config(
    config_root: Path, *, template_dir: Path | None, plugin_dir: Path | None,
    job_model: str | None = None, equipment: list[dict[str, Any]] | None = None,
    skill_fetch: Callable[[dict[str, Any]], bytes] | None = None,
    gateway: tuple[str, str] | None = None,
) -> dict[str, Any]:
    if config_root.exists(): shutil.rmtree(config_root, ignore_errors=True)
    skills_dst = config_root / 'skills'
    skills_dst.mkdir(parents=True, exist_ok=True)
    sources = (template_dir, plugin_dir)
    for src in sources:
        if src is None or not src.is_dir(): continue
        for item in (src / 'skills').iterdir() if (src / 'skills').is_dir() else []:
            if item.is_dir():
                dst = skills_dst / item.name
                (shutil.rmtree(dst, ignore_errors=True), shutil.copytree(item, dst))
    servers: dict[str, Any] = {}
    for src in sources:
        path = src / 'mcp.json' if src is not None else None
        if path is not None and path.is_file():
            try: servers.update(json.loads(path.read_text(encoding='utf-8')).get('mcpServers') or {})
            except (OSError, ValueError, AttributeError): continue
    equipment = equipment or []
    skills = materialize_equipment_skills(config_root, equipment, skill_fetch)
    env_keys = []
    for name, server in collect_equipment_mcp(equipment).items():
        env_keys.extend(server.get('env') or {})
        servers[name] = {k: v for k, v in server.items() if k != 'env'}
    if servers: _write_private(config_root / 'mcp.json', json.dumps({'mcpServers': servers}, ensure_ascii=False, indent=2) + '\n')
    write_magpie_settings(config_root, job_model=job_model, gateway=gateway)
    return {
        'servers': sorted(servers), 'mcp_env_keys': sorted(set(env_keys)),
        'skills': skills,
    }
