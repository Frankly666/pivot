from __future__ import annotations
from contextlib import contextmanager
import json, os, re, stat, subprocess, tempfile
from pathlib import Path
from time import monotonic
from pivot_worker.git_contract import MAX_BODY, MAX_TEXT_BYTES, OID, valid_paths
from pivot_worker.pinned_repo import resolved_checkout
from pivot_worker.workspace import worktree_for
class UnsupportedFile(ValueError):
    pass
def _ensure(ok):
    if not ok: raise UnsupportedFile()
def _timeout(ok):
    if not ok: raise subprocess.TimeoutExpired('snapshot', 5)
def _git(git_dir, objects, deadline, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update({
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
        'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0',
        'GIT_NO_LAZY_FETCH': '1', 'GIT_NO_REPLACE_OBJECTS': '1',
        'GIT_LITERAL_PATHSPECS': '1', 'GIT_OBJECT_DIRECTORY': str(objects),
    })
    left = deadline - monotonic()
    _timeout(left > 0)
    return subprocess.run(
        ['git', '--git-dir', str(git_dir), '-c', 'core.hooksPath=' + os.devnull,
         '-c', 'protocol.allow=never', '-c', 'core.fsmonitor=false', *args],
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=left, check=False,
    )
def _checked(git_dir, objects, deadline, *args):
    result = _git(git_dir, objects, deadline, *args)
    _ensure(not result.returncode)
    return result.stdout
def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
def _fd_read(parent, name, limit):
    with os.fdopen(fd := os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent), 'rb') as stream:
        start = os.fstat(fd)
        _ensure(stat.S_ISREG(start.st_mode) and start.st_nlink == 1 and start.st_size <= limit)
        data = stream.read(limit + 1)
        end = os.fstat(fd)
        try:
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError: raise UnsupportedFile() from None
        _ensure(len(data) <= limit and len({_stamp(x) for x in (start, end, current)}) == 1)
    return data
@contextmanager
def _dir_fd(path, parent=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)
def _working_file(fd, parts):
    try:
        if len(parts) == 1:
            return _fd_read(fd, parts[0], MAX_TEXT_BYTES)
        with _dir_fd(parts[0], fd) as child:
            result = _working_file(child, parts[1:])
            _ensure(_stamp(os.fstat(child)) == _stamp(os.stat(parts[0], dir_fd=fd, follow_symlinks=False)))
            return result
    except FileNotFoundError: return None
def _git_admin(repo, workspace, root_fd):
    marker = _fd_read(root_fd, '.git', 4096).decode().strip()
    _ensure(marker.startswith('gitdir: '))
    admin, admins = Path(marker[8:]), repo / '.git' / 'worktrees'
    _ensure(admin.parent == admins and admin == admin.resolve() and admin.name == workspace.name and admin.is_dir())
    with _dir_fd(admin) as fd:
        checks = (_fd_read(fd, 'gitdir', 4096).decode().strip() == str(workspace / '.git'), _fd_read(fd, 'commondir', 64).decode().strip() == '../..')
    _ensure(all(checks))
    return admin
def _head(admin):
    with _dir_fd(admin) as fd:
        sha = _fd_read(fd, 'HEAD', 128).decode('ascii').strip()
    _ensure(re.fullmatch(OID, sha) is not None)
    return sha
@contextmanager
def _objects(repo):
    objects = repo / '.git' / 'objects'
    _ensure(objects == objects.resolve() and objects.is_dir() and objects.stat().st_uid == os.getuid())
    _ensure(all(
        not ((objects / 'info' / n).is_symlink() or (objects / 'info' / n).exists()
             or (objects / 'info').is_symlink())
        for n in ('alternates', 'http-alternates')
    ))
    with tempfile.TemporaryDirectory(prefix='pivot-object-read-') as private:
        git_dir = Path(private)
        ((git_dir / 'HEAD').write_text('ref: refs/heads/unused\n'), (git_dir / 'refs').mkdir(), (git_dir / 'objects').mkdir())
        yield git_dir, objects, monotonic() + 5
def _base_entries(view, base, paths):
    raw = _checked(*view, 'ls-tree', '-z', '--full-tree', base, '--', *paths)
    return {p.decode(): tuple(h.decode('ascii').split()) for rec in raw.split(b'\0') if rec for h, p in [rec.split(b'\t', 1)]}
def _base_file(view, entry):
    if entry is None: return None
    mode, kind, oid = entry
    _ensure(mode in {'100644', '100755'} and kind == 'blob' and re.fullmatch(OID, oid) is not None)
    body = _checked(*view, 'cat-file', 'blob', oid)
    _ensure(int(_checked(*view, 'cat-file', '-s', oid)) <= MAX_TEXT_BYTES and len(body) <= MAX_TEXT_BYTES)
    return body
def _utf8(body):
    if body is None: return None
    _ensure(b'\0' not in body)
    return body.decode('utf-8')
def capture(job, workspace, cfg):
    pin = job.get('repo') or {}
    local, allowed = cfg.git_snapshot_paths.get(pin.get('key'), ()), job.get('git_snapshot_paths', ())
    if not valid_paths(local) or not valid_paths(allowed) or job.get('access') != 'worktree': return None
    paths = sorted(set(local).intersection(allowed))
    if not paths or workspace != worktree_for(cfg.state_dir, job['job_id']) or workspace != workspace.resolve(): return None
    return _capture(job, workspace, cfg, pin, paths)
def _capture(job, workspace, cfg, pin, paths):
    repo = resolved_checkout(cfg.project_root, cfg.projects, pin)
    snapshot = {'base_sha': pin['base_sha'], 'scanned_paths': [], 'omitted_paths': [], 'files': []}
    with _dir_fd(workspace) as fd, _objects(repo) as view:
        admin, head = _git_admin(repo, workspace, fd), None
        head = _head(admin)
        if any(_checked(*view, 'cat-file', '-t', oid).strip() != b'commit' for oid in (pin['base_sha'], head)): return None
        snapshot.update(head_sha=head, ref_name=None)
        entries = _base_entries(view, pin['base_sha'], paths)
        for path in paths:
            try:
                before, after = _utf8(_base_file(view, entries.get(path))), _utf8(_working_file(fd, path.split('/')))
                if before != after:
                    snapshot['files'].append({'path': path, 'before': before, 'after': after})
                snapshot['scanned_paths'].append(path)
            except (OSError, UnsupportedFile, UnicodeError):
                snapshot['omitted_paths'].append(path)
        if admin != _git_admin(repo, workspace, fd) or head != _head(admin): return None
    while len(json.dumps(snapshot, ensure_ascii=False, separators=(',', ':')).encode()) > MAX_BODY:
        removed = snapshot['files'].pop()
        snapshot['scanned_paths'].remove(removed['path'])
        snapshot['omitted_paths'].append(removed['path'])
    return json.dumps(snapshot, ensure_ascii=False, separators=(',', ':')).encode()
