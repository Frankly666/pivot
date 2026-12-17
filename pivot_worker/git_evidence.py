"""Capture explicit regular files only, from the verified local Git worktree."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import os
import json
import re
import stat
import subprocess
import tempfile
from time import monotonic

from pivot_worker.git_contract import MAX_BODY, MAX_TEXT_BYTES, OID, valid_paths
from pivot_worker.pinned_repo import resolved_checkout
from pivot_worker.workspace import worktree_for


class UnsupportedFile(ValueError):
    pass


def _git(git_dir, objects, deadline, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
               GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_LITERAL_PATHSPECS="1",
               GIT_OBJECT_DIRECTORY=str(objects))
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise subprocess.TimeoutExpired('snapshot', 5)
    return subprocess.run(
        ["git", "--git-dir", str(git_dir), "-c", "core.hooksPath=" + os.devnull,
         "-c", "protocol.allow=never", "-c", "core.fsmonitor=false", *args],
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=remaining, check=False)


def _checked(git_dir, objects, deadline, *args):
    result = _git(git_dir, objects, deadline, *args)
    if result.returncode:
        raise UnsupportedFile()
    return result.stdout


def _fd_read(parent, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        start = os.fstat(fd)
        if not stat.S_ISREG(start.st_mode) or start.st_nlink != 1 or start.st_size > limit:
            raise UnsupportedFile()
        data = stream.read(limit + 1)
        end = os.fstat(fd)
        try:
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            raise UnsupportedFile() from None
        if len(data) > limit or not _stamp(start) == _stamp(end) == _stamp(current):
            raise UnsupportedFile()
    return data


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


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
            try:
                current = os.stat(parts[0], dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                raise UnsupportedFile() from None
            if _stamp(os.fstat(child)) != _stamp(current):
                raise UnsupportedFile()
            return result
    except FileNotFoundError:
        return None


def _git_admin(repo, workspace, root_fd):
    """The worktree pointer must name its own registered admin directory, not an arbitrary repo."""
    marker = _fd_read(root_fd, ".git", 4096).decode().strip()
    if not marker.startswith("gitdir: "):
        raise UnsupportedFile()
    admin = Path(marker.removeprefix("gitdir: "))
    admins = repo / ".git" / "worktrees"
    if (admin.parent != admins or admin != admin.resolve() or admin.name != workspace.name
            or not admin.is_dir()):
        raise UnsupportedFile()
    with _dir_fd(admin) as fd:
        if _fd_read(fd, "gitdir", 4096).decode().strip() != str(workspace / ".git"):
            raise UnsupportedFile()
        if _fd_read(fd, "commondir", 64).decode().strip() != "../..":
            raise UnsupportedFile()
    return admin


def _head(admin):
    # Private coding starts detached. If an executor changed it to a branch,
    # report no capture rather than resolving an unreviewed ref/config chain.
    with _dir_fd(admin) as fd:
        sha = _fd_read(fd, "HEAD", 128).decode("ascii").strip()
    if not re.fullmatch(OID, sha):
        raise UnsupportedFile()
    return sha


@contextmanager
def _objects(repo):
    objects = repo / ".git" / "objects"
    if objects != objects.resolve() or not objects.is_dir() or objects.stat().st_uid != os.getuid():
        raise UnsupportedFile()
    # Object lookup never opens the live repository config. Reject alternate
    # stores and their path redirects instead of loading them from Git.
    for name in ("alternates", "http-alternates"):
        path = objects / "info" / name
        if path.is_symlink() or path.exists() or path.parent.is_symlink():
            raise UnsupportedFile()
    with tempfile.TemporaryDirectory(prefix="pivot-object-read-") as private:
        git_dir = Path(private)
        (git_dir / "HEAD").write_text("ref: refs/heads/unused\n")
        (git_dir / "refs").mkdir()
        (git_dir / "objects").mkdir()
        yield git_dir, objects, monotonic() + 5


def _base_entries(view, base, paths):
    raw = _checked(*view, "ls-tree", "-z", "--full-tree", base, "--", *paths)
    entries = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        header, path = record.split(b"\t", 1)
        entries[path.decode()] = tuple(header.decode("ascii").split(" "))
    return entries


def _base_file(view, entry):
    if entry is None:
        return None
    mode, kind, oid = entry
    if mode not in {"100644", "100755"} or kind != "blob" or not re.fullmatch(OID, oid):
        raise UnsupportedFile()
    if int(_checked(*view, "cat-file", "-s", oid)) > MAX_TEXT_BYTES:
        raise UnsupportedFile()
    body = _checked(*view, "cat-file", "blob", oid)
    if len(body) > MAX_TEXT_BYTES:
        raise UnsupportedFile()
    return body


def _utf8(body):
    if body is None:
        return None
    if b"\0" in body:
        raise UnsupportedFile()
    return body.decode("utf-8")


def capture(job, workspace, cfg):
    pin = job.get("repo") or {}
    local = cfg.git_snapshot_paths.get(pin.get("key"), ())
    allowed = job.get("git_snapshot_paths", ())
    if not valid_paths(local) or not valid_paths(allowed) or job.get("access") != "worktree":
        return None
    paths = sorted(set(local).intersection(allowed))
    if not paths or workspace != worktree_for(cfg.state_dir, job["job_id"]) or workspace != workspace.resolve():
        return None
    repo = resolved_checkout(cfg.project_root, cfg.projects, pin)
    snapshot = {"base_sha": pin["base_sha"], "scanned_paths": [], "omitted_paths": [], "files": []}
    with _dir_fd(workspace) as fd, _objects(repo) as view:
        admin = _git_admin(repo, workspace, fd)
        head = _head(admin)
        for oid in (pin["base_sha"], head):
            if _checked(*view, "cat-file", "-t", oid).strip() != b"commit":
                return None
        snapshot["head_sha"], snapshot["ref_name"] = head, None
        entries = _base_entries(view, pin["base_sha"], paths)
        for path in paths:
            try:
                before = _utf8(_base_file(view, entries.get(path)))
                after = _utf8(_working_file(fd, path.split("/")))
                if before != after:
                    change = {"path": path, "before": before, "after": after}
                    snapshot["files"].append(change)
                snapshot["scanned_paths"].append(path)
            except (OSError, UnsupportedFile, UnicodeError):
                snapshot["omitted_paths"].append(path)
        if admin != _git_admin(repo, workspace, fd) or head != _head(admin):
            return None
    while True:
        body = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()
        if len(body) <= MAX_BODY:
            return body
        removed = snapshot["files"].pop()
        snapshot["scanned_paths"].remove(removed["path"])
        snapshot["omitted_paths"].append(removed["path"])
