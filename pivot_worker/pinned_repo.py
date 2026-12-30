from pathlib import Path
import os
import re
import subprocess


class WorkspaceBindingError(RuntimeError):
    pass


def git_local(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    command = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "protocol.allow=never", "-C", str(root), *args]
    return subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=15, check=True).stdout.strip()


def _private_dirs(*paths):
    return all(p.stat().st_uid == os.getuid() and not p.stat().st_mode & 18 for p in paths)


def _valid_pin(pin):
    return (isinstance(pin, dict) and set(pin) == {"key", "base_sha"}
            and isinstance(pin["key"], str) and isinstance(pin["base_sha"], str)
            and re.fullmatch(r"[a-z][a-z0-9-]{1,39}", pin["key"])
            and re.fullmatch(r"[0-9a-f]{40}", pin["base_sha"]))


def resolved_checkout(root, entries, pin):
    if root is None or not root.is_absolute() or root != root.resolve() or not _valid_pin(pin):
        raise WorkspaceBindingError("unverified project root")
    key, sha = pin["key"], pin["base_sha"]
    entry = entries.get(key)
    if (not isinstance(entry, dict) or set(entry) != {"directory", "base_sha"}
            or entry["base_sha"] != sha or not isinstance(entry["directory"], str)):
        raise WorkspaceBindingError("project is not configured on this Worker")
    rel, repo = Path(entry["directory"]), root / entry["directory"]
    if (rel.is_absolute() or ".." in rel.parts or repo == root or repo != repo.resolve()
            or not repo.is_dir() or not _private_dirs(root, repo) or not (repo / ".git").is_dir()
            or (repo / ".git").is_symlink()):
        raise WorkspaceBindingError("checkout is outside the allowed Worker root")
    return repo


def verified_checkout(root, entries, pin):
    repo = resolved_checkout(root, entries, pin)
    try:
        top = git_local(repo, "rev-parse", "--show-toplevel")
        sha = git_local(repo, "rev-parse", "--verify", pin["base_sha"] + "^{commit}")
        if top != str(repo) or sha != pin["base_sha"]:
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
    if isinstance(value, str):
        for root in (workspace, *private_roots):
            if root is not None:
                value = value.replace(str(root), "[工作区]")
        return value
    if isinstance(value, list):
        return [without_local_roots(v, workspace, *private_roots) for v in value]
    if isinstance(value, dict):
        return {k: without_local_roots(v, workspace, *private_roots) for k, v in value.items()}
    return value


def evidence_detail(detail, workspace, *private_roots):
    safe = without_local_roots(detail, workspace, *private_roots)
    safe.pop("workspace_path", None)
    if not detail.get("path"):
        return safe
    try:
        path = Path(detail["path"])
        relative = path.relative_to(workspace) if path.is_absolute() else path
        if ".." in relative.parts or relative == Path("."):
            raise ValueError
        safe["path"] = relative.as_posix()
    except ValueError:
        for field in ("path", "additions", "deletions"):
            safe.pop(field, None)
    return safe
