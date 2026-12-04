"""`pivot_worker doctor`: read-only self-check. It lists models and asks the control plane who it is; it never calls a model.

Every check is one line of plain language (or one entry of `--json`). Only variable *names* are ever printed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from pivot_worker import onboard
from pivot_worker.config import ExecutorProfile, WorkerConfig, parse_profile
from pivot_worker.env import inherited_names, stripped_names
from pivot_worker.protocol import WorkerHttpClient



def _check(name: str, ok: bool, detail: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail, **extra}


def _cli_version(tool_class: str) -> tuple[bool, str]:
    binary = shutil.which("codex" if tool_class == "codex" else "claude")
    if not binary:
        return False, f"{tool_class}: 未安装"
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{tool_class}: 无法执行（{type(exc).__name__}）"
    version = (out.stdout or "").strip()
    return bool(version), f"{tool_class}: {version or '无版本输出'}"


def _models(gateway_url: str, timeout: float = 5.0) -> list[str]:
    req = urllib.request.Request(f"{gateway_url.rstrip('/')}/v1/models", method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    rows = data.get("data") if isinstance(data, dict) else None
    return [str(m.get("id")) for m in rows if isinstance(m, dict) and m.get("id")] if isinstance(rows, list) else []


def _closest(model: str, catalog: list[str]) -> list[str]:
    """Models that share the most with the wanted id, so a typo is obvious from the suggestions."""
    tail = model.rsplit("/", 1)[-1].lower()
    scored = sorted(catalog, key=lambda m: (-len(set(tail) & set(m.rsplit("/", 1)[-1].lower())), m))
    same_prefix = [m for m in scored if m.split("/", 1)[0] == model.split("/", 1)[0]][:5]
    return same_prefix or scored[:5]


def _mode(path: Path) -> int:
    try:
        return path.stat().st_mode & 0o777
    except OSError:
        return -1


def run_doctor(cfg: WorkerConfig, *, home: Path | None = None, environ: dict[str, str] | None = None, client: WorkerHttpClient | None = None) -> list[dict[str, Any]]:
    """All checks, in the order a human reads them. Nothing here writes or calls a model."""
    home = home or onboard.config_dir()
    environ = dict(os.environ if environ is None else environ)
    checks: list[dict[str, Any]] = []
    ok = sys.version_info >= onboard.PYTHON_MIN
    checks.append(_check("python", ok, f"Python {'.'.join(map(str, sys.version_info[:3]))}（需要 ≥ 3.11.4）"))
    mode = _mode(cfg.state_dir)
    checks.append(_check("state_dir", mode in (0o700, 0o755, 0o750), f"状态目录 {cfg.state_dir} 权限 {oct(mode)}", mode=oct(mode)))
    for tool_class in cfg.enabled_executors:
        good, detail = _cli_version(tool_class)
        checks.append(_check(f"cli:{tool_class}", good, detail))
    catalog: list[str] = []
    try:
        catalog = _models(cfg.gateway_url)
        checks.append(_check("gateway", bool(catalog), f"Magpie {cfg.gateway_url} 可达，目录 {len(catalog)} 个模型"))
    except Exception as exc:  # noqa: BLE001 - an unreachable gateway is a failed check, not a crash
        checks.append(_check("gateway", False, f"Magpie {cfg.gateway_url} 不可达（{type(exc).__name__}）"))
    cli = client or WorkerHttpClient(cfg.server_url, cfg.worker_id, cfg.secret)
    profiles: dict[str, ExecutorProfile | None] = {}
    for tool_class in cfg.enabled_executors:
        try:
            profiles[tool_class] = parse_profile(tool_class, cli.get_profile(tool_class))
        except Exception:  # noqa: BLE001 - the control-plane check below reports the failure
            profiles[tool_class] = None
    wanted: list[str] = []
    for prof in profiles.values():
        wanted += [m for m in (prof.model if prof else "", prof.fallback_model if prof else "") if m]
    if not wanted:
        wanted = [m for m in (cfg.readonly_model, cfg.fallback_model) if m]
    missing = [m for m in dict.fromkeys(wanted) if m not in catalog]
    detail = "档案模型都在 Magpie 目录中" if not missing else "；".join(f"{m} 不在目录中，最相近：{', '.join(_closest(m, catalog))}" for m in missing)
    checks.append(_check("profile_models", not missing, detail, models=sorted(dict.fromkeys(wanted)), missing=missing, catalog_size=len(catalog)))
    try:
        status, body = cli.health()
        checks.append(_check("control_plane", status == 200, f"控制面 {cfg.server_url} → HTTP {status}", body=body))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("control_plane", False, f"控制面 {cfg.server_url} 不可达（{type(exc).__name__}）"))
    cred = cfg.state_dir / "enrollment.json"
    mode, has_cred = _mode(cred), bool(cfg.worker_id and cfg.secret)
    if not has_cred:
        checks.append(_check("credential", False, f"凭据 {cred}：未接入", mode=oct(mode)))
    else:
        try:
            status = cli.credential_status()
            good = status not in (401, 403)
            checks.append(_check("credential", good, f"凭据 {cred} 权限 {oct(mode)}，worker_id={cfg.worker_id}，控制面{'接受' if good else '拒绝'}（HTTP {status}）",
                                 mode=oct(mode), status=status, worker_id=cfg.worker_id))
        except Exception as exc:  # noqa: BLE001 - unverifiable is not "valid"
            checks.append(_check("credential", False, f"凭据 {cred} 无法验证（{type(exc).__name__}）", mode=oct(mode)))
    alive = onboard.daemon_alive(home)
    checks.append(_check("daemon", alive, f"守护进程（{home}）：{'存活' if alive else '未运行'}"))
    checks.append(_check("child_env", True, "子进程只继承白名单变量；其余全部剥离（仅列名字）",
                         inherited=inherited_names(environ), stripped=stripped_names(environ)))
    return checks


def doctor_report(cfg: WorkerConfig, *, as_json: bool = False, **kw: Any) -> tuple[int, str]:
    """Exit code and text: plain lines for a human, one JSON object with `--json`; both carry the same verdict."""
    checks = run_doctor(cfg, **kw)
    ok = all(c["ok"] for c in checks)
    if as_json:
        return (0 if ok else 1), json.dumps({"ok": ok, "checks": checks}, ensure_ascii=False, indent=2)
    return (0 if ok else 1), "\n".join(f"{'通过' if c['ok'] else '失败'}  {c['name']}: {c['detail']}" for c in checks)
