"""Kernel-side registry of work repositories for `access=worktree` jobs.

The registry maps a stable key (stored on `TaskSpec.repo` / `tasks.repo` and the
job envelope's `repo.key`) to a local filesystem path that a worker may use as
the source for `git worktree add`. This is a machine deployment fact owned by the
kernel — it deliberately does not live in a plugin manifest, the worker toml, or
a new PIVOT_* env var.

Rules (per the step-0 brief):
- The registered path MUST NOT be a live checkout serving traffic; use a bare
  clone / mirror instead, so `git worktree add` writes its metadata there.
- A single repo at startup (key `console`); more can be registered later. The
  first registered key is the default for worktree jobs while there is no
  per-task repo choice on the Dispatch contract (Option B would add that).

Shape: `pivot_ledger` may not import `pivot_app`, but `pivot_app` imports
`pivot_ledger`, so the table lives here and both layers read it.
"""

from __future__ import annotations

# key -> absolute filesystem path of a git repository a worker may derive
# worktrees from (normal checkout with .git/, or a bare repository).
WORK_REPOS: dict[str, str] = {
    "console": "/workspace/pivot-repo-mirror.git",
}

# Envelope repo shape helper: {"key": ..., "path": ...} (+ optional base_ref).
# Path is what the worker actually reads; key is the stable anchor for UI/archival.
DEFAULT_REPO_KEY = next(iter(WORK_REPOS), None)


def repo_entry(key: str | None, base_ref: str | None = None) -> dict[str, str] | None:
    """Resolve a registry key into the full envelope repo entry.

    Unknown or missing keys resolve to None (job falls back to scratch, same as
    before) — a bad registry entry must never turn into a fabricated path.
    """
    resolved = WORK_REPOS.get(str(key or "").strip()) if key else None
    if resolved is None:
        return None
    entry: dict[str, str] = {"key": str(key).strip(), "path": resolved}
    if base_ref:
        entry["base_ref"] = base_ref
    return entry
