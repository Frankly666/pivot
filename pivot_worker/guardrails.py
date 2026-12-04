"""Worker physical boundary guardrails (stdlib only)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import MutableMapping

DEFAULT_BLOCKED_PUSH_URL = "disabled://blocked-by-pivot-worker-boundary-guard"
# The executor subprocess must never see control-plane, database or Magpie credentials. Everything
# PIVOT_*/MAGPIE_*/POSTGRES_* goes; the host re-adds the runtime switches it wants the child to see
# (PIVOT_ALLOW_EXTERNAL_WRITE, GIT_CONFIG_*) after stripping.
FORBIDDEN_ENV_EXACT = frozenset({"DATABASE_URL", "PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE", "PGOPTIONS", "PGSERVICE"})
FORBIDDEN_ENV_PREFIXES = ("PIVOT_", "MAGPIE_", "POSTGRES_")


def strip_control_plane_secrets(env: MutableMapping[str, str]) -> None:
    for key in list(env.keys()):
        if key in FORBIDDEN_ENV_EXACT or key.startswith(FORBIDDEN_ENV_PREFIXES):
            env.pop(key)


def ensure_boundary_guard_shims(guard_bin_dir: Path) -> Path:
    guard_bin_dir.mkdir(parents=True, exist_ok=True)
    for cli_name in ("gh", "glab"):
        shim = guard_bin_dir / cli_name
        script = (
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            "if [[ \"${PIVOT_ALLOW_EXTERNAL_WRITE:-0}\" != \"1\" ]]; then\n"
            "  case \"${1:-}:${2:-}\" in\n"
            "    pr:create|pr:merge|mr:create|mr:merge|release:*|repo:delete|api:*)\n"
            f"      echo \"[PIVOT-GUARD] Blocked {cli_name} $*\" >&2; exit 126;;\n"
            "  esac\nfi\n"
            f"CLEAN_PATH=\"$(echo \"${{PATH:-}}\" | tr ':' '\\n' | grep -Fxv \"{guard_bin_dir}\" | paste -sd: -)\"\n"
            f"REAL_BIN=\"$(PATH=\"$CLEAN_PATH\" command -v {cli_name} || true)\"\n"
            f"[[ -n \"$REAL_BIN\" && -x \"$REAL_BIN\" ]] && exec \"$REAL_BIN\" \"$@\"\n"
            f"echo \"{cli_name}: not installed\" >&2; exit 127\n"
        )
        if not shim.exists() or shim.read_text(encoding="utf-8") != script:
            shim.write_text(script, encoding="utf-8")
            os.chmod(shim, 0o755)
    return guard_bin_dir


def apply_git_boundary_config(env: MutableMapping[str, str], *, external_approved: bool) -> None:
    env["PIVOT_ALLOW_EXTERNAL_WRITE"] = "1" if external_approved else "0"
    kv: list[tuple[str, str]] = []
    if not external_approved:
        kv.extend([("remote.origin.pushurl", DEFAULT_BLOCKED_PUSH_URL), ("remote.upstream.pushurl", DEFAULT_BLOCKED_PUSH_URL)])
    kv.extend([("safe.directory", "*"), ("advice.detachedHead", "false"), ("user.name", "Pivot Worker"), ("user.email", "worker@pivot.invalid")])
    env["GIT_CONFIG_COUNT"] = str(len(kv))
    for i, (k, v) in enumerate(kv):
        env[f"GIT_CONFIG_KEY_{i}"] = k
        env[f"GIT_CONFIG_VALUE_{i}"] = v
