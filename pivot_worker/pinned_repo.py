"""Verify a path-free job identity against the execution host's private TOML."""

from pathlib import Path
import os
import re
import subprocess


class WorkspaceBindingError(RuntimeError):
    """An unverified checkout must not start the executor."""


def git_local(root, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "protocol.allow=never", "-C", str(root), *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    ).stdout.strip()


def _private_dirs(*paths):
    return all(p.stat().st_uid == os.getuid() and not (p.stat().st_mode & 0o022) for p in paths)


def resolved_checkout(root, entries, pin):
    if root is None or root != root.resolve() or not root.is_absolute() or not isinstance(pin, dict):
        raise WorkspaceBindingError("unverified project root")
    key, sha = pin.get("key"), pin.get("base_sha")
    if (
        set(pin) != {"key", "base_sha"}
        or not isinstance(key, str)
        or not isinstance(sha, str)
        or not re.fullmatch(r"[a-z][a-z0-9-]{1,39}", key)
        or not re.fullmatch(r"[0-9a-f]{40}", sha)
    ):
        raise WorkspaceBindingError("missing immutable project identity")
    entry = entries.get(key)
    if (
        not isinstance(entry, dict)
        or set(entry) != {"directory", "base_sha"}
        or entry["base_sha"] != sha
        or not isinstance(entry["directory"], str)
    ):
        raise WorkspaceBindingError("project is not configured on this Worker")
    rel = Path(entry["directory"])
    repo = root / rel
    if (
        rel.is_absolute()
        or ".." in rel.parts
        or repo == root
        or repo != repo.resolve()
        or not repo.is_dir()
        or not _private_dirs(root, repo)
        or not (repo / ".git").is_dir()
        or (repo / ".git").is_symlink()
    ):
        raise WorkspaceBindingError("checkout is outside the allowed Worker root")
    return repo


def verified_checkout(root, entries, pin):
    repo = resolved_checkout(root, entries, pin)
    sha = pin["base_sha"]
    try:
        if (
            git_local(repo, "rev-parse", "--show-toplevel") != str(repo)
            or git_local(repo, "rev-parse", "--verify", sha + "^{commit}") != sha
        ):
            raise WorkspaceBindingError("pinned checkout is not available")
    except (subprocess.SubprocessError, OSError, UnicodeError):
        raise WorkspaceBindingError("pinned checkout is not available") from None
    return repo


def repo_inventory(root, projects):
    if root is None or len(projects) > 16:
        return {}
    ready = {}
    for key, entry in projects.items():
        try:
            sha = entry["base_sha"]
            verified_checkout(root, projects, {"key": key, "base_sha": sha})
        except (WorkspaceBindingError, KeyError, TypeError, OSError):
            continue
        ready[key] = sha
    return ready


def without_local_roots(value, workspace, *private_roots):
    """Remove known host-root strings from coding evidence; not an execution sandbox."""
    if isinstance(value, str):
        for root in (workspace, *private_roots):
            if root is not None:
                value = value.replace(str(root), "[工作区]")
    elif isinstance(value, list):
        value = [without_local_roots(item, workspace, *private_roots) for item in value]
    elif isinstance(value, dict):
        value = {k: without_local_roots(v, workspace, *private_roots) for k, v in value.items()}
    return value


def evidence_detail(detail, workspace, *private_roots):
    safe = without_local_roots(detail, workspace, *private_roots)
    safe.pop("workspace_path", None)
    if detail.get("path"):
        path = Path(detail["path"])
        try:
            relative = path.relative_to(workspace) if path.is_absolute() else path
            if ".." in relative.parts or relative == Path("."):
                raise ValueError
            safe["path"] = relative.as_posix()
        except ValueError:
            for field in ("path", "additions", "deletions"):
                safe.pop(field, None)
    return safe
