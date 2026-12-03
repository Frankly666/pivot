"""Isolated workspace and git worktree manager (stdlib only)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path


def _run_git(cwd: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(["git", "-C", str(cwd), "-c", "safe.directory=*", *args], capture_output=True, text=True, timeout=15, check=False)
    return proc.returncode, (proc.stdout or "").strip()


def prepare_workspace(job: dict[str, Any], work_root: Path) -> Path:  # type: ignore[name-defined]
    access = str(job.get("access") or "readonly")
    job_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(job.get("job_id") or "job"))[:48]
    repo_info = job.get("repo") or {}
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


def materialize_claude_config(
    config_root: Path,
    *,
    template_dir: Path | None,
    plugin_dir: Path | None,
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
    return config_root
