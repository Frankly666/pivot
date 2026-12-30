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
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from pivot_app.executor_catalog import ALL_EXECUTOR_IDS, ALL_EXECUTOR_SPECS, DEFAULT_EXECUTORS
from pivot_app.onboarding_templates import _BOOTSTRAP_TEMPLATE, _REMOTE_TEMPLATE
KNOWN_CLASSES: tuple[str, ...] = DEFAULT_EXECUTORS.ids()
ALL_CLASSES: tuple[str, ...] = ALL_EXECUTOR_IDS
MAGPIE_AGENTS = {spec.id: spec.magpie_agent for spec in ALL_EXECUTOR_SPECS}
DEFAULT_MODEL = "workbuddy/hy4std"
FALLBACK_MODEL = "workbuddy/hy4flash"
JOIN_CODE_TTL_S = 1800
MAX_ACTIVE_JOIN_CODES = 5
ROOT = Path(__file__).resolve().parents[1]
CLASS_LABELS = {spec.id: spec.label for spec in ALL_EXECUTOR_SPECS}
CLASS_VERSION_CHECKS = {spec.id: spec.version_cmd for spec in ALL_EXECUTOR_SPECS}
MODEL_LABELS: dict[str, str] = {DEFAULT_MODEL: "hy4std", FALLBACK_MODEL: "hy4flash"}
LOCAL_WORKER_STATE = Path.home() / ".config" / "pivot2" / "worker"
_VENDOR_PREFIXES = ("magpie/workbuddy/", "workbuddy/", "magpie/")
default_profile = lambda: {"model": DEFAULT_MODEL, "fallback_model": FALLBACK_MODEL, "allowed_access": ["readonly"], "max_concurrent": 1, "timeout_s": 900, "effort": "low", "heartbeat_interval_s": 5, "enabled": True}
def validate_classes(classes: list[str] | tuple[str, ...], *, allow_acp: bool = False) -> list[str]:
    allowed = ALL_CLASSES if allow_acp else KNOWN_CLASSES
    out: list[str] = []
    for cls in classes:
        if cls not in allowed or len(out) >= len(allowed):
            raise ValueError(f"unknown executor class: {cls}")
        if cls not in out:
            out.append(cls)
    if not out:
        raise ValueError("at least one executor class required")
    return out
def validate_server(server: str) -> str:
    parsed = urlparse(server)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or any(c in server for c in " \t\n'\"$;|&<>`"):
        raise ValueError("invalid server origin")
    return server.rstrip("/")
def _class_model(classes: list[str], models: dict[str, str]) -> str:
    ids = {str(models.get(c, DEFAULT_MODEL) or DEFAULT_MODEL) for c in validate_classes(classes, allow_acp=True)}
    only = next(iter(ids)) if len(ids) == 1 else ""
    return only if only and all(ch.isalnum() or ch in "/._-@" for ch in only) and len(only) <= 128 else DEFAULT_MODEL
magpie_lines = lambda classes, models=None: [f"magpie {MAGPIE_AGENTS[c]} {_class_model([c], models or {})}" for c in validate_classes(classes, allow_acp=True)]
bootstrap_command = lambda server, join_code, classes: (lambda root: f"curl -fsSL {root}/api/v1/user/worker-bootstrap.sh | bash -s -- --server {root} --join-code {join_code} --executors {','.join(validate_classes(classes, allow_acp=True))}")(validate_server(server))
render_local_command = lambda server, join_code, classes, models=None: (lambda root: " && ".join([*magpie_lines(classes, models), bootstrap_command(root, join_code, classes)]))(validate_server(server))
def render_remote_prompt(server: str, join_code: str, classes: list[str], models: dict[str, str] | None = None) -> str:
    known, root = validate_classes(classes, allow_acp=True), validate_server(server)
    model = models or {}
    catalog = "\n".join(f"   - {CLASS_LABELS[c]}（{c}）：Magpie 模型 {_class_model([c], model)}" for c in known)
    steps = "\n".join(f"   - {CLASS_LABELS[c]}：`magpie {MAGPIE_AGENTS[c]} {_class_model([c], model)}`，再确认 `{CLASS_VERSION_CHECKS[c]}` 有输出" for c in known)
    return _REMOTE_TEMPLATE.format(server=root, join_code=join_code, class_catalog=catalog, class_steps=steps, version_checks="、".join(f"`{CLASS_VERSION_CHECKS[c]}`" for c in known), command="   " + bootstrap_command(root, join_code, known))
def worker_package(root: str) -> tuple[bytes, str]:
    base, buf = Path(root) / "pivot_worker", io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for path in sorted(base.glob("*.py")):
            data = path.read_bytes()
            ti = tarfile.TarInfo(name=f"pivot_worker/{path.name}")
            ti.size, ti.mtime, ti.mode = len(data), 0, 0o644
            tf.addfile(ti, io.BytesIO(data))
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()
package_bytes = lambda: worker_package(str(ROOT))[0]
package_sha256 = lambda: worker_package(str(ROOT))[1]
render_bootstrap_script = lambda: _BOOTSTRAP_TEMPLATE.replace("__PKG_SHA256__", package_sha256())
class LocalSetupError(RuntimeError):
    def __init__(self, message: str, steps: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message, self.steps = message, list(steps or [])
ApplyLocalError = LocalSetupError
friendly_model_label = lambda model: (lambda raw: "自定义模型" if not raw else (lambda rest: MODEL_LABELS.get(raw, MODEL_LABELS.get(rest, "自定义模型" if "/" in raw and rest == raw else rest or "自定义模型")))(next((raw[len(p):] for p in _VENDOR_PREFIXES if raw.startswith(p)), raw)))((model or "").strip())
def resolve_magpie_bin(explicit: str | None = None) -> str:
    from pivot_app.settings import configured_magpie_bin
    candidate = (explicit or configured_magpie_bin()).strip() or shutil.which("magpie")
    if not candidate:
        raise LocalSetupError("未找到 magpie 命令，请确认本机已安装 Magpie 且在 PATH 中。")
    return candidate
def bind_magpie(executor_class: str, model: str, *, magpie_bin: str | None = None, runner: Callable[..., subprocess.CompletedProcess[str]] | None = None) -> dict[str, Any]:
    known, safe_model, run = validate_classes([executor_class])[0], _class_model([executor_class], {executor_class: model}), runner or subprocess.run
    agent, cmd_display = MAGPIE_AGENTS[known], f"magpie {MAGPIE_AGENTS[known]} {safe_model}"
    try:
        completed = run([resolve_magpie_bin(magpie_bin), agent, safe_model], check=False, capture_output=True, text=True, timeout=120)
    except FileNotFoundError as exc:
        raise LocalSetupError(f"无法启动 magpie：{exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise LocalSetupError("magpie 绑定超时，请稍后重试。") from exc
    stderr, stdout = (completed.stderr or "").strip(), (completed.stdout or "").strip()
    if completed.returncode:
        err = (stderr or stdout or f"退出码 {completed.returncode}")[:400]
        raise LocalSetupError(f"Magpie 绑定失败：{err}", steps=[{"cmd": cmd_display, "ok": False, "stderr_excerpt": err}])
    return {"cmd": cmd_display, "ok": True, "stderr_excerpt": (stderr or stdout)[:400]}
def _managed_config(server: str, state: Path, classes: list[str]) -> str:
    rows = [f'server_url = {json.dumps(server, ensure_ascii=False)}', 'name = "worker-local"', f'state_dir = {json.dumps(str(state), ensure_ascii=False)}', 'gateway_url = "http://127.0.0.1:3425"', "executors = " + json.dumps(classes), "heartbeat_interval_s = 5.0", "readonly_only = true", ""]
    return "\n".join(rows)
def check_local_config(state: Path, server: str) -> list[str]:
    config, identity = state / "pivot2.toml", state / "enrollment.json"
    try:
        if any(p.is_symlink() for p in (state, config, identity)):
            raise ValueError
        if not config.exists() and not identity.exists():
            if state.exists() and any(state.iterdir()):
                raise ValueError
            return []
        info = json.loads(identity.read_text(encoding="utf-8"))
        if not isinstance(info, dict) or info.get("server_url") != server or not all(isinstance(info.get(k), str) and info[k] for k in ("worker_id", "secret")):
            raise ValueError
        if not config.exists():
            return []
        classes = validate_classes(tomllib.loads(config.read_text(encoding="utf-8"))["executors"])
        if tomllib.loads(config.read_text(encoding="utf-8")) != tomllib.loads(_managed_config(server, state.resolve(), classes)):
            raise ValueError
        return classes
    except (OSError, ValueError, KeyError, TypeError):
        raise LocalSetupError("LOCAL_CONFIG_CONFLICT") from None
def write_local_worker_config(server: str, classes: list[str], *, state_dir: Path | None = None, worker_id: str = "", secret: str = "") -> dict[str, Any]:
    root, known, target = validate_server(server), validate_classes(classes), (state_dir or LOCAL_WORKER_STATE).expanduser()
    merged = check_local_config(target, root)
    (target.mkdir(parents=True, exist_ok=True), target.chmod(0o700))
    if worker_id and secret:
        try:
            with (target / "enrollment.json").open("x", encoding="utf-8") as out:
                (os.fchmod(out.fileno(), 0o600), json.dump({"server_url": root, "worker_id": worker_id, "secret": secret}, out), out.write("\n"))
        except FileExistsError:
            raise LocalSetupError("LOCAL_CONFIG_CONFLICT") from None
    ordered, toml_path = [c for c in KNOWN_CLASSES if c in merged or c in known], target / "pivot2.toml"
    (toml_path.write_text(_managed_config(root, target.resolve(), ordered), encoding="utf-8"), toml_path.chmod(0o600))
    return {"cmd": f"pivot_worker setup --executors {','.join(ordered)}", "ok": True, "stderr_excerpt": f"state_dir={target} executors={','.join(ordered)}"}
_local_setup_reply = lambda ok, classes, models, steps, error=None, command=None: {"ok": ok, "classes": classes, "models": models, "steps": steps, "error": error, "command": command}
def local_executor_setup(classes: list[str], models: dict[str, str], *, server: str, also_enroll_worker: bool = True, state_dir: Path | None = None, magpie_bin: str | None = None, runner: Callable[..., subprocess.CompletedProcess[str]] | None = None, enroll_credential: tuple[str, str] | None = None, join_code_for_fallback: str = "jc_LOCAL") -> dict[str, Any]:
    known, resolved, steps = validate_classes(classes), {}, []
    resolved = {c: _class_model([c], {c: models.get(c, DEFAULT_MODEL)}) for c in known}
    fallback = " && ".join(magpie_lines(known, resolved))
    try:
        if also_enroll_worker:
            check_local_config((state_dir or LOCAL_WORKER_STATE).expanduser(), validate_server(server))
        steps.extend(bind_magpie(c, resolved[c], magpie_bin=magpie_bin, runner=runner) for c in known)
        if also_enroll_worker:
            wid, sec, target = *(enroll_credential or ("", "")), (state_dir or LOCAL_WORKER_STATE).expanduser().resolve()
            if not wid and not (target / "enrollment.json").is_file():
                raise LocalSetupError("本机执行机尚未登记。请先完成一次接入，或由控制面在本机签发登记凭据后再试。", steps=steps)
            steps.append(write_local_worker_config(server, known, state_dir=state_dir, worker_id=wid, secret=sec))
    except LocalSetupError as exc:
        return _local_setup_reply(False, known, resolved, list(exc.steps) or steps, exc.message, None if exc.message == "LOCAL_CONFIG_CONFLICT" else fallback)
    except ValueError as exc:
        return _local_setup_reply(False, known, resolved, steps, str(exc), fallback)
    return _local_setup_reply(True, known, resolved, steps)
def apply_local_executor(executor_class: str, model: str, *, server: str, also_enroll_worker: bool = True, state_dir: Path | None = None, magpie_bin: str | None = None, runner: Callable[..., subprocess.CompletedProcess[str]] | None = None, enroll_credential: tuple[str, str] | None = None) -> dict[str, Any]:
    result = local_executor_setup([executor_class], {executor_class: model}, server=server, also_enroll_worker=also_enroll_worker, state_dir=state_dir, magpie_bin=magpie_bin, runner=runner, enroll_credential=enroll_credential)
    if not result["ok"]:
        raise LocalSetupError(result.get("error") or "本机配置失败", steps=list(result.get("steps") or []))
    known = result["classes"][0]
    return {"ok": True, "class": known, "magpie_agent": MAGPIE_AGENTS[known], "model": result["models"][known], "steps": result["steps"]}
