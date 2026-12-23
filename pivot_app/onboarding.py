"""Executor class presets and one-click onboarding renderers (ADR-0005 §1-3, §9).

All product copy lives here; the UI only displays the returned command/prompt.
Local executor-local-setup writes Magpie + worker state on this machine (no clipboard).
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from pivot_app.executor_catalog import DEFAULT_EXECUTORS
from pivot_app.onboarding_templates import _BOOTSTRAP_TEMPLATE, _REMOTE_TEMPLATE

KNOWN_CLASSES: tuple[str, ...] = DEFAULT_EXECUTORS.ids()
MAGPIE_AGENTS = DEFAULT_EXECUTORS.magpie_agents()
DEFAULT_MODEL = "workbuddy/hy4std"
FALLBACK_MODEL = "workbuddy/hy4flash"
JOIN_CODE_TTL_S = 1800
MAX_ACTIVE_JOIN_CODES = 5
ROOT = Path(__file__).resolve().parents[1]

CLASS_LABELS = DEFAULT_EXECUTORS.labels()
CLASS_VERSION_CHECKS = DEFAULT_EXECUTORS.version_checks()


def default_profile() -> dict:
    """ADR §1 JSON shape; stored under settings(namespace="executor", key=<class>)."""
    return {
        "model": DEFAULT_MODEL,
        "fallback_model": FALLBACK_MODEL,
        "allowed_access": ["readonly"],
        "max_concurrent": 1,
        "timeout_s": 900,
        "effort": "low",
        "heartbeat_interval_s": 5,
        "enabled": True,
    }


def validate_classes(classes: list[str] | tuple[str, ...]) -> list[str]:
    """Order-preserving de-duplication; any known class (up to len(KNOWN_CLASSES)), nothing else."""
    out: list[str] = []
    for cls in classes:
        if cls not in KNOWN_CLASSES or len(out) >= len(KNOWN_CLASSES):
            raise ValueError(f"unknown executor class: {cls}")
        if cls not in out:
            out.append(cls)
    if not out:
        raise ValueError("at least one executor class required")
    return out


def validate_server(server: str) -> str:
    """Keep the rendered shell command free of quoting surprises."""
    parsed = urlparse(server)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or any(c in server for c in " \t\n'\"$;|&<>`"):
        raise ValueError("invalid server origin")
    return server.rstrip("/")


def _class_model(classes: list[str], models: dict[str, str]) -> str:
    """The configured profile model, when every class agrees; otherwise the hy4 default."""
    ids = {str(models.get(c, DEFAULT_MODEL) or DEFAULT_MODEL) for c in validate_classes(classes)}
    only = next(iter(ids)) if len(ids) == 1 else ""
    return only if only and all(ch.isalnum() or ch in "/._-@" for ch in only) and len(only) <= 128 else DEFAULT_MODEL


def magpie_lines(classes: list[str], models: dict[str, str] | None = None) -> list[str]:
    model = _class_model(classes, models or {})
    return [f"magpie {MAGPIE_AGENTS[cls]} {model}" for cls in validate_classes(classes)]


def bootstrap_command(server: str, join_code: str, classes: list[str]) -> str:
    return (
        f"curl -fsSL {validate_server(server)}/api/v1/user/worker-bootstrap.sh | bash -s -- "
        f"--server {server.rstrip('/')} --join-code {join_code} --executors {','.join(validate_classes(classes))}"
    )


def render_local_command(server: str, join_code: str, classes: list[str], models: dict[str, str] | None = None) -> str:
    """One shell-friendly line: Magpie class wiring, then the form-the-walker bootstrap."""
    validate_server(server)
    return " && ".join([*magpie_lines(classes, models), bootstrap_command(server, join_code, classes)])


def render_remote_prompt(server: str, join_code: str, classes: list[str], models: dict[str, str] | None = None) -> str:
    """One maintained remote prompt (ADR §3): per-class Magpie wiring on the shared model pipeline."""
    known = validate_classes(classes)
    root = validate_server(server)
    catalog = "\n".join(
        f"   - {CLASS_LABELS[c]}（{c}）：Magpie 模型 {_class_model([c], models or {})}" for c in known
    )
    steps = "\n".join(
        f"   - {CLASS_LABELS[c]}：`magpie {MAGPIE_AGENTS[c]} {_class_model([c], models or {})}`，"
        f"再确认 `{CLASS_VERSION_CHECKS[c]}` 有输出"
        for c in known
    )
    return _REMOTE_TEMPLATE.format(
        server=root,
        join_code=join_code,
        class_catalog=catalog,
        class_steps=steps,
        version_checks="、".join(f"`{CLASS_VERSION_CHECKS[c]}`" for c in known),
        command="   " + bootstrap_command(root, join_code, known),
    )


@lru_cache(maxsize=2)
def worker_package(root: str) -> tuple[bytes, str]:
    """Deterministic gzip of pivot_worker/*.py (fixed order, mtime and modes)."""
    base = Path(root) / "pivot_worker"
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for path in sorted(base.glob("*.py")):
                ti = tarfile.TarInfo(name=f"pivot_worker/{path.name}")
                data = path.read_bytes()
                ti.size, ti.mtime, ti.mode = len(data), 0, 0o644
                tf.addfile(ti, io.BytesIO(data))
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


def package_bytes() -> bytes:
    return worker_package(str(ROOT))[0]


def package_sha256() -> str:
    return worker_package(str(ROOT))[1]


def render_bootstrap_script() -> str:
    return _BOOTSTRAP_TEMPLATE.replace("__PKG_SHA256__", package_sha256())



# --- Local one-click setup (ADR-0005 §2 same-host exception) -------------------
# ADR-0005 §2 normally rejects "control plane runs pivot_worker setup server-side".
# Same-host loopback (control plane + Magpie on 127.0.0.1) is an explicit exception:
# POST /api/v1/user/executor-local-setup may subprocess Magpie CLI + enroll/setup the
# local worker. Remote machines still use join-code prompts only. Magpie :3425 has no
# HTTP "set agent model" API — CLI is the source of truth. materialize_claude_config
# remains job-isolation only and is NOT used by this Settings path. Never guide /login.

MODEL_LABELS: dict[str, str] = {
    "workbuddy/hy4std": "hy4std",
    "workbuddy/hy4flash": "hy4flash",
}

LOCAL_WORKER_STATE = Path.home() / ".config" / "pivot2" / "worker"
_VENDOR_PREFIXES = ("magpie/workbuddy/", "workbuddy/", "magpie/")


class LocalSetupError(RuntimeError):
    """Step failure with Chinese message; caller may still return fallback command."""

    def __init__(self, message: str, steps: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.steps = list(steps or [])


# Back-compat alias used by early SA-20 drafts
ApplyLocalError = LocalSetupError


def friendly_model_label(model: str) -> str:
    """UI-only label: never surface vendor prefixes like workbuddy/."""
    raw = (model or "").strip()
    if not raw:
        return "自定义模型"
    if raw in MODEL_LABELS:
        return MODEL_LABELS[raw]
    rest = raw
    for prefix in _VENDOR_PREFIXES:
        if rest.startswith(prefix):
            rest = rest[len(prefix):]
            break
    if rest in MODEL_LABELS:
        return MODEL_LABELS[rest]
    if "/" in raw and rest == raw:
        return "自定义模型"
    return rest or "自定义模型"


def resolve_magpie_bin(explicit: str | None = None) -> str:
    from pivot_app.settings import configured_magpie_bin
    candidate = (explicit or configured_magpie_bin()).strip()
    if candidate:
        return candidate
    found = shutil.which("magpie")
    if not found:
        raise LocalSetupError("未找到 magpie 命令，请确认本机已安装 Magpie 且在 PATH 中。")
    return found


def bind_magpie(
    executor_class: str,
    model: str,
    *,
    magpie_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Run `magpie {agent} {model}` on this machine (CLI is the config source of truth)."""
    known = validate_classes([executor_class])[0]
    agent = MAGPIE_AGENTS[known]
    safe_model = _class_model([known], {known: model})
    bin_path = resolve_magpie_bin(magpie_bin)
    cmd = [bin_path, agent, safe_model]
    cmd_display = f"magpie {agent} {safe_model}"
    run = runner or subprocess.run
    try:
        completed = run(cmd, check=False, capture_output=True, text=True, timeout=120)
    except FileNotFoundError as exc:
        raise LocalSetupError(f"无法启动 magpie：{exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise LocalSetupError("magpie 绑定超时，请稍后重试。") from exc
    stderr = (completed.stderr or "").strip()
    stdout = (completed.stdout or "").strip()
    if completed.returncode != 0:
        err = stderr or stdout or f"退出码 {completed.returncode}"
        raise LocalSetupError(
            f"Magpie 绑定失败：{err[:400]}",
            steps=[{"cmd": cmd_display, "ok": False, "stderr_excerpt": err[:400]}],
        )
    return {
        "cmd": cmd_display,
        "ok": True,
        "stderr_excerpt": (stderr or stdout)[:400],
    }


def _managed_config(server: str, state: Path, classes: list[str]) -> str:
    return "\n".join([
        f'server_url = {json.dumps(server, ensure_ascii=False)}',
        'name = "worker-local"',
        f'state_dir = {json.dumps(str(state), ensure_ascii=False)}',
        'gateway_url = "http://127.0.0.1:3425"',
        "executors = " + json.dumps(classes),
        "heartbeat_interval_s = 5.0",
        "readonly_only = true",
        "",
    ])


def check_local_config(state: Path, server: str) -> list[str]:
    """Only reconfigure a matching, locally managed file. Preserve custom labels and identities."""
    config, identity = state / "pivot2.toml", state / "enrollment.json"
    try:
        if any(p.is_symlink() for p in (state, config, identity)):
            raise ValueError
        if not config.exists() and not identity.exists():
            if state.exists() and any(state.iterdir()):
                raise ValueError
            return []
        info = json.loads(identity.read_text(encoding="utf-8"))
        if not isinstance(info, dict) or info.get("server_url") != server:
            raise ValueError
        if not all(isinstance(info.get(k), str) and info[k] for k in ("worker_id", "secret")):
            raise ValueError
        if not config.exists():
            return []
        data = tomllib.loads(config.read_text(encoding="utf-8"))
        classes = validate_classes(data["executors"])
        if data != tomllib.loads(_managed_config(server, state.resolve(), classes)):
            raise ValueError
        return classes
    except (OSError, ValueError, KeyError, TypeError):
        raise LocalSetupError("LOCAL_CONFIG_CONFLICT") from None


def write_local_worker_config(
    server: str,
    classes: list[str],
    *,
    state_dir: Path | None = None,
    worker_id: str = "",
    secret: str = "",
) -> dict[str, Any]:
    """Idempotent merge of classes into ~/.config/pivot2/worker (pivot_worker setup equivalent)."""
    root = validate_server(server)
    known = validate_classes(classes)
    target = (state_dir or LOCAL_WORKER_STATE).expanduser()
    merged = check_local_config(target, root)
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    if worker_id and secret:
        try:
            with (target / "enrollment.json").open("x", encoding="utf-8") as out:
                os.fchmod(out.fileno(), 0o600)
                json.dump({"server_url": root, "worker_id": worker_id, "secret": secret}, out)
                out.write("\n")
        except FileExistsError:
            raise LocalSetupError("LOCAL_CONFIG_CONFLICT") from None
    ordered = [c for c in KNOWN_CLASSES if c in merged or c in known]
    toml_path = target / "pivot2.toml"
    toml_path.write_text(_managed_config(root, target.resolve(), ordered), encoding="utf-8")
    toml_path.chmod(0o600)
    return {
        "cmd": f"pivot_worker setup --executors {','.join(ordered)}",
        "ok": True,
        "stderr_excerpt": f"state_dir={target} executors={','.join(ordered)}",
    }


def _local_setup_reply(ok: bool, classes: list[str], models: dict[str, str], steps: list[dict[str, Any]], error: str | None = None, command: str | None = None) -> dict[str, Any]:
    return {"ok": ok, "classes": classes, "models": models, "steps": steps, "error": error, "command": command}


def local_executor_setup(
    classes: list[str],
    models: dict[str, str],
    *,
    server: str,
    also_enroll_worker: bool = True,
    state_dir: Path | None = None,
    magpie_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    enroll_credential: tuple[str, str] | None = None,
    join_code_for_fallback: str = "jc_LOCAL",
) -> dict[str, Any]:
    """Same-host Magpie bind + worker setup. On failure, includes copyable `command` fallback."""
    known = validate_classes(classes)
    resolved_models = {c: _class_model([c], {c: models.get(c, DEFAULT_MODEL)}) for c in known}
    steps: list[dict[str, Any]] = []
    fallback = " && ".join(magpie_lines(known, resolved_models))
    try:
        if also_enroll_worker:
            check_local_config((state_dir or LOCAL_WORKER_STATE).expanduser(), validate_server(server))
        for cls in known:
            steps.append(bind_magpie(cls, resolved_models[cls], magpie_bin=magpie_bin, runner=runner))
        if also_enroll_worker:
            wid, sec = enroll_credential or ("", "")
            target = (state_dir or LOCAL_WORKER_STATE).expanduser().resolve()
            if not wid and not (target / "enrollment.json").is_file():
                raise LocalSetupError("本机执行机尚未登记。请先完成一次接入，或由控制面在本机签发登记凭据后再试。", steps=steps)
            steps.append(write_local_worker_config(server, known, state_dir=state_dir, worker_id=wid, secret=sec))
    except LocalSetupError as exc:
        cmd = None if exc.message == "LOCAL_CONFIG_CONFLICT" else fallback
        return _local_setup_reply(False, known, resolved_models, list(exc.steps) or steps, exc.message, cmd)
    except ValueError as exc:
        return _local_setup_reply(False, known, resolved_models, steps, str(exc), fallback)
    return _local_setup_reply(True, known, resolved_models, steps)


def apply_local_executor(
    executor_class: str,
    model: str,
    *,
    server: str,
    also_enroll_worker: bool = True,
    state_dir: Path | None = None,
    magpie_bin: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    enroll_credential: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Single-class wrapper kept for unit helpers; prefer local_executor_setup."""
    result = local_executor_setup(
        [executor_class],
        {executor_class: model},
        server=server,
        also_enroll_worker=also_enroll_worker,
        state_dir=state_dir,
        magpie_bin=magpie_bin,
        runner=runner,
        enroll_credential=enroll_credential,
    )
    if not result["ok"]:
        raise LocalSetupError(result.get("error") or "本机配置失败", steps=list(result.get("steps") or []))
    known = result["classes"][0]
    return {
        "ok": True,
        "class": known,
        "magpie_agent": MAGPIE_AGENTS[known],
        "model": result["models"][known],
        "steps": result["steps"],
    }
