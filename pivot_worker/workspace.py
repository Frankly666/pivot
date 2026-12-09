"""Isolated workspace and git worktree manager (stdlib only)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

# Only Magpie gateway wiring is copied from the operator's Claude settings into the
# per-job CLAUDE_CONFIG_DIR. Everything else (other secrets, personal preferences) stays out.
MAGPIE_GATEWAY_ENV_KEYS = frozenset({
    "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_MODEL_CAPABILITIES",
})
DEFAULT_MAGPIE_URL = "http://127.0.0.1:3425"
DEFAULT_MAGPIE_TOKEN = "magpie"  # local gateway token used by `magpie claude` (same as host settings)


def _run_git(cwd: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(["git", "-C", str(cwd), "-c", "safe.directory=*", *args], capture_output=True, text=True, timeout=15, check=False)
    return proc.returncode, (proc.stdout or "").strip()


def _is_worktree_source(path: Path) -> bool:
    """A usable source for `git worktree add`: a normal checkout (.git/) or a bare repository.

    A bare clone has no `.git` subdirectory, so the old `.git`-exists check alone silently
    dropped bare sources back to scratch.
    """
    if (path / ".git").exists():
        return True
    rc, out = _run_git(path, "rev-parse", "--is-bare-repository")
    return rc == 0 and out == "true"


def prepare_workspace(job: dict[str, Any], work_root: Path) -> Path:
    access = str(job.get("access") or "readonly")
    job_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(job.get("job_id") or "job"))[:48]
    repo_info = job.get("repo") or {}
    repo_path = Path(str(repo_info.get("path"))) if isinstance(repo_info, dict) and repo_info.get("path") else None
    if access == "readonly" or repo_path is None or not (repo_path.exists() and _is_worktree_source(repo_path)):
        ws = work_root / "scratch" / job_id
        ws.mkdir(parents=True, exist_ok=True)
        return ws

    wt_dir = work_root / "worktrees" / job_id
    wt_dir.parent.mkdir(parents=True, exist_ok=True)
    if wt_dir.exists():
        return wt_dir
    # Drop stale registrations (worktree dirs deleted out from under us, e.g. a
    # crashed run): `worktree add -B pivot/<job>` fails with "already used by
    # worktree at ..." if a prunable entry lingers on the same branch name.
    _run_git(repo_path, "worktree", "prune")
    base_ref = str(repo_info.get("base_ref") or "HEAD")
    rc, base_sha = _run_git(repo_path, "rev-parse", "--verify", f"{base_ref}^{{commit}}")
    if rc != 0 or not base_sha:
        _, base_sha = _run_git(repo_path, "rev-parse", "HEAD")
    branch = f"pivot/{job_id}"
    subprocess.run(["git", "-C", str(repo_path), "worktree", "add", "-B", branch, str(wt_dir), base_sha], capture_output=True, timeout=30, check=True)
    return wt_dir


def _host_claude_settings() -> dict[str, Any]:
    """The operator's Magpie-wired Claude settings, if present and readable."""
    raw_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    paths = [Path(raw_dir).expanduser() / "settings.json"] if raw_dir else []
    paths.append(Path.home() / ".claude" / "settings.json")
    for path in paths:
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def magpie_gateway_env(host_settings: dict[str, Any] | None = None) -> dict[str, str]:
    """Gateway env for the isolated CLAUDE_CONFIG_DIR: copy only wiring keys, never unrelated secrets.

    A host settings file without Magpie wiring is ignored; environment values or the local
    Magpie defaults then take over so the daemon never depends on a parent Claude session.
    """
    settings = _host_claude_settings() if host_settings is None else host_settings
    env = settings.get("env") if isinstance(settings, dict) else None
    copied = {k: str(v) for k, v in (env or {}).items() if k in MAGPIE_GATEWAY_ENV_KEYS and v is not None} if isinstance(env, dict) else {}
    is_magpie = str(os.environ.get("ANTHROPIC_BASE_URL") or "").startswith(("http://127.0.0.1:3425", "http://localhost:3425"))
    base = copied.get("ANTHROPIC_BASE_URL") or (os.environ.get("ANTHROPIC_BASE_URL") if is_magpie else "") or str(os.environ.get("PIVOT_MAGPIE_URL") or "").strip() or DEFAULT_MAGPIE_URL
    token = copied.get("ANTHROPIC_AUTH_TOKEN") or (os.environ.get("ANTHROPIC_AUTH_TOKEN") if is_magpie else "") or str(os.environ.get("PIVOT_MAGPIE_TOKEN") or "").strip() or DEFAULT_MAGPIE_TOKEN
    return {**copied, "ANTHROPIC_BASE_URL": base.rstrip("/"), "ANTHROPIC_AUTH_TOKEN": token}


def write_magpie_settings(config_root: Path, *, job_model: str | None = None, host_settings: dict[str, Any] | None = None) -> Path:
    """Materialize settings.json with Magpie gateway wiring into the job config dir.

    Called from `materialize_claude_config`; `--model` on the CLI remains authoritative,
    and interactive takeover reuses this same config dir.
    """
    data: dict[str, Any] = {"env": magpie_gateway_env(host_settings)}
    model = str(job_model or "").strip()
    if "/" in model and not any(ch.isspace() for ch in model):
        data["model"] = model
    path = config_root / "settings.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def materialize_claude_config(
    config_root: Path,
    *,
    template_dir: Path | None,
    plugin_dir: Path | None,
    job_model: str | None = None,
) -> Path:
    """Overlay read-only worker template + per-job plugin skills/mcp into CLAUDE_CONFIG_DIR."""
    if config_root.exists():
        shutil.rmtree(config_root, ignore_errors=True)
    skills_dst = config_root / "skills"
    skills_dst.mkdir(parents=True, exist_ok=True)
    for src in (template_dir, plugin_dir):
        if src is None or not src.is_dir():
            continue
        s_dir = src / "skills"
        if s_dir.is_dir():
            for item in s_dir.iterdir():
                if item.is_dir():
                    dst = skills_dst / item.name
                    if dst.exists():
                        shutil.rmtree(dst)
                    shutil.copytree(item, dst)
        mcp = src / "mcp.json"
        if mcp.is_file():
            shutil.copy2(mcp, config_root / "mcp.json")
    write_magpie_settings(config_root, job_model=job_model)
    return config_root
