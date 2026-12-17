"""Isolated workspace and git worktree manager (stdlib only)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from pivot_worker.pinned_repo import WorkspaceBindingError, git_local, verified_checkout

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


def worktree_for(work_root, job_id):
    name = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(job_id or "job"))[:48]
    return work_root / "worktrees" / name


def prepare_workspace(job: dict[str, Any], work_root: Path, *, project_root=None, projects=None) -> Path:
    access = str(job.get("access") or "readonly")
    job_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(job.get("job_id") or "job"))[:48]
    repo_info = job.get("repo") or {}
    if access == "worktree":
        repo = verified_checkout(project_root, projects or {}, repo_info)
        directory = worktree_for(work_root, job_id)
        if directory.exists() or directory.is_symlink() or directory != directory.resolve():
            raise WorkspaceBindingError("existing worktree requires explicit review")
        directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            git_local(repo, "worktree", "add", "--detach", str(directory), repo_info["base_sha"])
            if git_local(directory, "rev-parse", "--verify", "HEAD") != repo_info["base_sha"]:
                raise WorkspaceBindingError("created worktree does not match the pin")
        except (subprocess.SubprocessError, OSError, UnicodeError):
            raise WorkspaceBindingError("could not create the pinned worktree") from None
        return directory
    repo_path = Path(str(repo_info.get("path"))) if isinstance(repo_info, dict) and repo_info.get("path") else None
    if access == "readonly" or repo_path is None or not (repo_path / ".git").exists():
        ws = work_root / "scratch" / job_id
        ws.mkdir(parents=True, exist_ok=True)
        return ws

    wt_dir = work_root / "worktrees" / job_id
    wt_dir.parent.mkdir(parents=True, exist_ok=True)
    if wt_dir.exists():
        return wt_dir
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
    from pivot_worker.config import gateway_defaults
    url_default, token_default = gateway_defaults()
    base = copied.get("ANTHROPIC_BASE_URL") or (os.environ.get("ANTHROPIC_BASE_URL") if is_magpie else "") or url_default or DEFAULT_MAGPIE_URL
    token = copied.get("ANTHROPIC_AUTH_TOKEN") or (os.environ.get("ANTHROPIC_AUTH_TOKEN") if is_magpie else "") or token_default or DEFAULT_MAGPIE_TOKEN
    return {**copied, "ANTHROPIC_BASE_URL": base.rstrip("/"), "ANTHROPIC_AUTH_TOKEN": token}


def write_magpie_settings(config_root: Path, *, job_model: str | None = None, host_settings: dict[str, Any] | None = None,
                          gateway: tuple[str, str] | None = None) -> Path:
    """Materialize settings.json with Magpie gateway wiring into the job config dir.

    Called from `materialize_claude_config`; `--model` on the CLI remains authoritative,
    and interactive takeover reuses this same config dir.
    """
    api_env = (magpie_gateway_env(host_settings) if gateway is None
               else {"ANTHROPIC_BASE_URL": gateway[0], "ANTHROPIC_AUTH_TOKEN": gateway[1]})
    data: dict[str, Any] = {"env": api_env}
    model = str(job_model or "").strip()
    if "/" in model and not any(ch.isspace() for ch in model):
        data["model"] = model
    path = config_root / "settings.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


def _write_private(path: Path, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(0o600)


def _materialize_skills(skills_dst: Path, equipment: list[dict[str, Any]], skill_fetch: Callable[[dict[str, Any]], bytes] | None) -> None:
    """Write each skill's text, fetched by its frozen digest and checked against it, to `skills/<slug>/SKILL.md`."""
    for ref in equipment:
        if ref.get("kind") != "skill":
            continue
        if skill_fetch is None:
            raise RuntimeError("this Worker cannot fetch skill text")
        slug = str(ref.get("slug") or "")
        # The name becomes a directory under the config dir, so it must be a plain slug.
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,39}", slug):
            raise RuntimeError(f"invalid skill slug: {slug!r}")
        data = skill_fetch(ref)
        if hashlib.sha256(data).hexdigest() != ref.get("sha256"):
            raise RuntimeError(f"skill content digest mismatch: {slug}")
        dst = skills_dst / slug
        shutil.rmtree(dst, ignore_errors=True)
        dst.mkdir(parents=True)
        _write_private(dst / "SKILL.md", data.decode("utf-8"))
        dst.chmod(0o700)


def _merge_equipment_mcp(servers: dict[str, Any], equipment: list[dict[str, Any]]) -> list[str]:
    """Fold the job's MCP definitions in by key and name the env keys the Worker must supply.

    A definition is frozen in the envelope as `<name>: {server}` and holds key names only. A key whose value
    is empty is left out of the file: an empty string there would override the real value in the executor's env.
    """
    env_keys: list[str] = []
    for ref in equipment:
        for name, server in ((ref.get("definition") or {}).items() if ref.get("kind") == "mcp" else []):
            filled = {k: v for k, v in (server.get("env") or {}).items() if v}
            servers[name] = {**server, "env": filled} if filled else {k: v for k, v in server.items() if k != "env"}
            env_keys.extend((server.get("env") or {}).keys())
    return env_keys


def materialize_claude_config(
    config_root: Path,
    *,
    template_dir: Path | None,
    plugin_dir: Path | None,
    job_model: str | None = None,
    equipment: list[dict[str, Any]] | None = None,
    skill_fetch: Callable[[dict[str, Any]], bytes] | None = None,
    gateway: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Overlay the Worker template, the plugin and the job's equipment into CLAUDE_CONFIG_DIR.

    Skills go to `skills/<slug>/SKILL.md` and are read by the executor on demand (progressive disclosure).
    MCP servers are merged by key into `mcp.json`; a readonly job carries none, which the control plane
    already guaranteed, and the executor always passes --strict-mcp-config. The directory is kept after
    the job ends: interactive takeover resumes from its `session_id`.
    """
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
                    shutil.rmtree(dst, ignore_errors=True)
                    shutil.copytree(item, dst)
    servers: dict[str, Any] = {}
    for src in (template_dir, plugin_dir):
        if src is not None and (src / "mcp.json").is_file():
            try:
                servers.update(json.loads((src / "mcp.json").read_text(encoding="utf-8")).get("mcpServers") or {})
            except (OSError, ValueError, AttributeError):
                continue
    _materialize_skills(skills_dst, equipment or [], skill_fetch)
    env_keys = _merge_equipment_mcp(servers, equipment or [])
    if servers:
        _write_private(config_root / "mcp.json", json.dumps({"mcpServers": servers}, ensure_ascii=False, indent=2) + "\n")
    write_magpie_settings(config_root, job_model=job_model, gateway=gateway)
    return {"servers": sorted(servers), "mcp_env_keys": sorted(set(env_keys)), "skills": [str(r.get("slug")) for r in equipment or [] if r.get("kind") == "skill"]}
