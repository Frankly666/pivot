"""Cross-platform atomic slot deployment engine for CVM (Linux) and macOS.

Zero third-party dependencies. Provides one consistent build -> install -> activate ->
health-check -> atomic rollback pipeline and native service unit generation
(`systemd` on Linux CVM, `launchd` on macOS) across both environments.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import plistlib
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import URLError
from urllib.request import urlopen

from deploy.production import ALLOWED_NEW_MIGRATIONS, TARGET_SCHEMA

MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 6000
_BUILD_RE = re.compile(r"[a-f0-9]{40}")
_SHA_RE = re.compile(r"[a-f0-9]{64}")
_VERSION_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}")

INCLUDE_PREFIXES = (
    "pivot_ai", "pivot_app", "pivot_cloud", "pivot_im", "pivot_ledger",
    "pivot_loop", "pivot_release_update", "pivot_tools", "pivot_worker",
    "deploy", "migrations", "plugins", "extensions", "agent", "skills", "frontend/dist",
)
INCLUDE_FILES = ("pyproject.toml", "alembic.ini")
REQUIRED_MEMBERS = frozenset({
    "pivot_app/main.py",
    "pivot_worker/__main__.py",
    "frontend/dist/index.html",
    "pyproject.toml",
})


class SlotError(RuntimeError):
    """Raised when a slot build, install, activation, or rollback check fails."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise SlotError(message)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_name = tmp.name
    os.replace(tmp_name, path)


def _atomic_symlink(link: Path, target: str) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    tmp = link.parent / f".{link.name}.tmp.{os.getpid()}"
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    os.symlink(target, tmp)
    os.replace(tmp, link)


def slot_migrations(slot_dir: Path) -> dict[str, str]:
    versions_dir = slot_dir / "migrations" / "versions"
    if not versions_dir.is_dir():
        return {}
    return {p.name: sha256_file(p) for p in sorted(versions_dir.glob("*.py"))}


def migrations_compatible(current: dict[str, str], candidate: dict[str, str]) -> bool:
    if not current.items() <= candidate.items():
        return False
    added = {k: v for k, v in candidate.items() if k not in current}
    return added.items() <= ALLOWED_NEW_MIGRATIONS.items()


def _iter_source_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in INCLUDE_FILES:
        p = repo_root / rel
        if p.is_file():
            files.append(p)
    for prefix in INCLUDE_PREFIXES:
        base = repo_root / prefix
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.is_symlink():
                continue
            if "__pycache__" in p.parts or p.suffix in {".pyc", ".pyo"}:
                continue
            files.append(p)
    return sorted(set(files))


def _git_head(repo_root: Path) -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_root, text=True).strip()
        if _BUILD_RE.fullmatch(out):
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return "0" * 40


@dataclass(frozen=True)
class SlotLayout:
    base: Path

    @property
    def releases(self) -> Path:
        return self.base / "releases"

    @property
    def current(self) -> Path:
        return self.base / "current"

    @property
    def history(self) -> Path:
        return self.base / "history.json"

    @property
    def state(self) -> Path:
        return self.base / "state"

    def ensure_dirs(self) -> None:
        self.releases.mkdir(parents=True, exist_ok=True)
        self.state.mkdir(parents=True, exist_ok=True)


def build_archive(
    repo_root: Path,
    out_dir: Path,
    *,
    version: str | None = None,
    commit_sha: str | None = None,
) -> tuple[Path, Path, dict[str, Any]]:
    """Build a deterministic portable release tarball + manifest for CVM and macOS."""
    repo_root = repo_root.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    commit = commit_sha or _git_head(repo_root)
    _require(_BUILD_RE.fullmatch(commit) is not None, f"invalid commit_sha: {commit}")
    ver = version or f"2.0.{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    _require(_VERSION_RE.fullmatch(ver) is not None, f"invalid version: {ver}")

    files = _iter_source_files(repo_root)
    rel_names = {p.relative_to(repo_root).as_posix() for p in files}
    missing = REQUIRED_MEMBERS - rel_names
    _require(not missing, f"incomplete source tree, missing: {sorted(missing)}")

    archive_path = out_dir / f"pivot-{ver}-{commit[:12]}.tar"
    with tarfile.open(archive_path, "w:", format=tarfile.GNU_FORMAT) as tar:
        for file_path in files:
            rel = file_path.relative_to(repo_root).as_posix()
            raw = file_path.read_bytes()
            info = tarfile.TarInfo(name=rel)
            info.size = len(raw)
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            info.mode = 0o755 if os.access(file_path, os.X_OK) else 0o644
            tar.addfile(info, io.BytesIO(raw))

    manifest: dict[str, Any] = {
        "channel": "production",
        "platform": "portable",
        "version": ver,
        "build_id": commit,
        "commit_sha": commit,
        "schema": TARGET_SCHEMA,
        "artifact_name": archive_path.name,
        "artifact_sha256": sha256_file(archive_path),
        "artifact_size": archive_path.stat().st_size,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inputs": {
            "pyproject_sha256": sha256_file(repo_root / "pyproject.toml"),
            "migrations": slot_migrations(repo_root),
        },
    }
    manifest_path = out_dir / f"pivot-{ver}-{commit[:12]}.manifest.json"
    _atomic_write_json(manifest_path, manifest)
    return archive_path, manifest_path, manifest


def install_slot(base: Path, archive: Path, manifest: dict[str, Any]) -> Path:
    """Verify and unpack a release archive into an immutable slot directory."""
    layout = SlotLayout(base.resolve())
    layout.ensure_dirs()
    build_id = str(manifest.get("build_id", ""))
    _require(_BUILD_RE.fullmatch(build_id) is not None and build_id == manifest.get("commit_sha"), "invalid_build_id")
    expected_sha = str(manifest.get("artifact_sha256", ""))
    _require(_SHA_RE.fullmatch(expected_sha) is not None and sha256_file(archive) == expected_sha, "archive_checksum")

    final_slot = layout.releases / build_id
    _require(not final_slot.exists() and not final_slot.is_symlink(), f"slot_exists:{build_id}")

    with tempfile.TemporaryDirectory(dir=layout.releases, prefix=".unpack-") as tmp_dir:
        staging = Path(tmp_dir) / build_id
        staging.mkdir(parents=True)
        seen: set[str] = set()
        total = 0
        with tarfile.open(archive, "r:") as tar:
            for member in tar:
                name = member.name
                total += member.size
                _require(
                    member.isreg() and not member.issparse() and member.size >= 0
                    and total <= MAX_ARCHIVE_BYTES and len(seen) < MAX_ARCHIVE_MEMBERS
                    and name not in seen and name == Path(name).as_posix()
                    and not Path(name).is_absolute() and ".." not in Path(name).parts
                    and not name.startswith(".") and name != "production-release.json",
                    f"invalid_archive_member:{name}",
                )
                seen.add(name)
                dest = staging / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                extracted = tar.extractfile(member)
                _require(extracted is not None, f"unreadable_member:{name}")
                dest.write_bytes(extracted.read())
                dest.chmod(0o755 if member.mode & 0o111 else 0o644)

        _require(REQUIRED_MEMBERS <= seen, "incomplete_archive")
        inputs = manifest.get("inputs")
        if isinstance(inputs, dict):
            _require(sha256_file(staging / "pyproject.toml") == inputs.get("pyproject_sha256"), "pyproject_mismatch")
            _require(slot_migrations(staging) == inputs.get("migrations"), "migrations_manifest_mismatch")
        if layout.current.is_symlink() and layout.current.resolve().is_dir():
            _require(
                migrations_compatible(slot_migrations(layout.current.resolve()), slot_migrations(staging)),
                "migration_incompatible",
            )
        _atomic_write_json(staging / "production-release.json", manifest)
        os.rename(staging, final_slot)
    return final_slot


def _read_history(layout: SlotLayout) -> list[dict[str, Any]]:
    if not layout.history.is_file():
        return []
    raw = json.loads(layout.history.read_text(encoding="utf-8"))
    return list(raw) if isinstance(raw, list) else []


def _default_health_probe(url: str) -> bool:
    try:
        with urlopen(url, timeout=5) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return isinstance(data, dict) and data.get("ok") is True
    except (URLError, OSError, ValueError):
        return False


def activate_slot(
    base: Path,
    build_id: str,
    *,
    health_url: str | None = None,
    health_probe: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Atomically switch `current` symlink to `build_id`; auto-roll back if health check fails."""
    layout = SlotLayout(base.resolve())
    target_slot = layout.releases / build_id
    meta_path = target_slot / "production-release.json"
    _require(_BUILD_RE.fullmatch(build_id) is not None and meta_path.is_file(), f"unknown_slot:{build_id}")

    previous_build: str | None = None
    if layout.current.is_symlink():
        prev_target = os.readlink(layout.current)
        if prev_target.startswith("releases/"):
            previous_build = prev_target.split("/", 1)[1]

    _atomic_symlink(layout.current, f"releases/{build_id}")
    if health_url:
        probe = health_probe or _default_health_probe
        if not probe(health_url):
            if previous_build and (layout.releases / previous_build).is_dir():
                _atomic_symlink(layout.current, f"releases/{previous_build}")
            raise SlotError(f"health_check_failed:{build_id}")

    history = _read_history(layout)
    entry = {
        "action": "activate",
        "build_id": build_id,
        "previous_build_id": previous_build,
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    history.append(entry)
    _atomic_write_json(layout.history, history[-50:])
    return entry


def rollback_slot(base: Path, *, to_build: str | None = None) -> dict[str, Any]:
    """Atomically roll back `current` to previous healthy slot (or explicit `to_build`)."""
    layout = SlotLayout(base.resolve())
    current_build = os.readlink(layout.current).split("/", 1)[1] if layout.current.is_symlink() else None
    history = _read_history(layout)
    target = to_build
    if target is None:
        for item in reversed(history):
            candidate = item.get("previous_build_id")
            if candidate and candidate != current_build and (layout.releases / candidate / "production-release.json").is_file():
                target = candidate
                break
    _require(bool(target), "no_previous_slot")
    assert target is not None
    _require((layout.releases / target / "production-release.json").is_file(), f"missing_rollback_slot:{target}")
    _atomic_symlink(layout.current, f"releases/{target}")
    entry = {
        "action": "rollback",
        "build_id": target,
        "previous_build_id": current_build,
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    history.append(entry)
    _atomic_write_json(layout.history, history[-50:])
    return entry


def slot_status(base: Path) -> dict[str, Any]:
    layout = SlotLayout(base.resolve())
    current_build = os.readlink(layout.current).split("/", 1)[1] if layout.current.is_symlink() else None
    installed = sorted(
        p.name for p in layout.releases.iterdir()
        if p.is_dir() and (p / "production-release.json").is_file()
    ) if layout.releases.is_dir() else []
    sys_name = platform.system().lower()
    return {
        "base": str(layout.base),
        "platform": sys_name,
        "supervisor": "launchd" if sys_name == "darwin" else "systemd",
        "current": current_build,
        "installed": installed,
        "history_count": len(_read_history(layout)),
    }


def render_service_unit(
    base: Path,
    *,
    target_platform: str = "auto",
    python_bin: Path | None = None,
    port: int = 8441,
    host: str = "127.0.0.1",
) -> tuple[str, str]:
    """Generate native supervisor config (`systemd` for CVM Linux, `launchd` for macOS)."""
    resolved = base.resolve()
    py = str(python_bin or (resolved / "venv/bin/python"))
    plat = platform.system().lower() if target_platform == "auto" else target_platform.lower()
    if plat == "linux":
        unit = (
            "[Unit]\n"
            "Description=Pivot2 Workbench Control Plane\n"
            "After=network-online.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"WorkingDirectory={resolved / 'current'}\n"
            f"ExecStart={py} -m uvicorn pivot_app.main:create_app --factory --host {host} --port {port}\n"
            f"Environment=PIVOT_ROOT_DIR={resolved / 'current'}\n"
            f"Environment=PIVOT_ARTIFACTS_DIR={resolved / 'state/blobs'}\n"
            f"Environment=PIVOT_ATTACHMENTS_DIR={resolved / 'state/attachments'}\n"
            "Restart=on-failure\n"
            "RestartSec=3\n"
            "UMask=0077\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )
        return "pivot2.service", unit
    if plat == "darwin":
        plist_obj = {
            "Label": "com.pivot.workbench",
            "ProgramArguments": [
                py, "-m", "uvicorn", "pivot_app.main:create_app",
                "--factory", "--host", host, "--port", str(port),
            ],
            "WorkingDirectory": str(resolved / "current"),
            "EnvironmentVariables": {
                "PIVOT_ROOT_DIR": str(resolved / "current"),
                "PIVOT_ARTIFACTS_DIR": str(resolved / "state/blobs"),
                "PIVOT_ATTACHMENTS_DIR": str(resolved / "state/attachments"),
            },
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": str(resolved / "state/pivot.out.log"),
            "StandardErrorPath": str(resolved / "state/pivot.err.log"),
            "Umask": 0o077,
        }
        return "com.pivot.workbench.plist", plistlib.dumps(plist_obj).decode("utf-8")
    raise SlotError(f"unsupported target platform: {plat}")


_SSH_HOST_RE = re.compile(r"[A-Za-z0-9._@:-]{1,128}")


def plan_remote_deploy(
    ssh_target: str,
    remote_base: str,
    archive_path: Path,
    manifest_path: Path,
    *,
    build_id: str,
    health_url: str | None = None,
    remote_python: str = "python3",
) -> list[list[str]]:
    """Return the exact ordered command plan for atomic remote CVM deployment."""
    _require(_SSH_HOST_RE.fullmatch(ssh_target) is not None and not ssh_target.startswith("-"), f"invalid_ssh_target:{ssh_target}")
    _require(bool(remote_base) and not remote_base.startswith("-") and ".." not in Path(remote_base).parts, f"invalid_remote_base:{remote_base}")
    _require(_BUILD_RE.fullmatch(build_id) is not None, f"invalid_build_id:{build_id}")
    stage = f"{remote_base.rstrip('/')}/incoming/{build_id[:12]}"
    rem_archive = f"{stage}/{archive_path.name}"
    rem_manifest = f"{stage}/{manifest_path.name}"
    health_arg = f" --health-url {shlex.quote(health_url)}" if health_url else ""
    remote_cmd = (
        f"set -euo pipefail; "
        f"cd {shlex.quote(remote_base)} && "
        f"{shlex.quote(remote_python)} -m deploy.slot_engine install "
        f"--base {shlex.quote(remote_base)} --archive {shlex.quote(rem_archive)} --manifest {shlex.quote(rem_manifest)} && "
        f"{shlex.quote(remote_python)} -m deploy.slot_engine activate "
        f"--base {shlex.quote(remote_base)} --build {shlex.quote(build_id)}{health_arg}"
    )
    return [
        ["ssh", ssh_target, f"mkdir -p {shlex.quote(stage)}"],
        ["scp", str(archive_path), str(manifest_path), f"{ssh_target}:{stage}/"],
        ["ssh", ssh_target, remote_cmd],
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pivot slot", description="Cross-platform atomic slot release engine")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build")
    p_build.add_argument("--repo", default=".")
    p_build.add_argument("--out", required=True)
    p_build.add_argument("--version", default=None)

    p_install = sub.add_parser("install")
    p_install.add_argument("--base", required=True)
    p_install.add_argument("--archive", required=True)
    p_install.add_argument("--manifest", required=True)

    p_act = sub.add_parser("activate")
    p_act.add_argument("--base", required=True)
    p_act.add_argument("--build", required=True)
    p_act.add_argument("--health-url", default=None)

    p_rb = sub.add_parser("rollback")
    p_rb.add_argument("--base", required=True)
    p_rb.add_argument("--to", default=None)

    p_st = sub.add_parser("status")
    p_st.add_argument("--base", required=True)

    p_unit = sub.add_parser("service-unit")
    p_unit.add_argument("--base", required=True)
    p_unit.add_argument("--platform", choices=("auto", "linux", "darwin"), default="auto")
    p_unit.add_argument("--port", type=int, default=8441)
    p_unit.add_argument("--host", default="127.0.0.1")

    p_dep = sub.add_parser("deploy", help="Build locally and atomically deploy to a CVM host over SSH")
    p_dep.add_argument("--repo", default=".")
    p_dep.add_argument("--ssh", required=True)
    p_dep.add_argument("--base", required=True)
    p_dep.add_argument("--health-url", default=None)
    p_dep.add_argument("--remote-python", default="python3")
    p_dep.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "build":
        archive, manifest_path, meta = build_archive(Path(args.repo), Path(args.out), version=args.version)
        print(json.dumps({"archive": str(archive), "manifest": str(manifest_path), **meta}, indent=2))
        return 0
    if args.cmd == "install":
        meta = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        slot = install_slot(Path(args.base), Path(args.archive), meta)
        print(json.dumps({"installed": str(slot), "build_id": meta["build_id"]}, indent=2))
        return 0
    if args.cmd == "activate":
        print(json.dumps(activate_slot(Path(args.base), args.build, health_url=args.health_url), indent=2))
        return 0
    if args.cmd == "rollback":
        print(json.dumps(rollback_slot(Path(args.base), to_build=args.to), indent=2))
        return 0
    if args.cmd == "status":
        print(json.dumps(slot_status(Path(args.base)), indent=2))
        return 0
    if args.cmd == "service-unit":
        filename, content = render_service_unit(
            Path(args.base), target_platform=args.platform, port=args.port, host=args.host,
        )
        print(f"# {filename}\n{content}", end="")
        return 0
    if args.cmd == "deploy":
        with tempfile.TemporaryDirectory(prefix="pivot-deploy-") as tmp:
            archive, manifest_path, meta = build_archive(Path(args.repo), Path(tmp))
            commands = plan_remote_deploy(
                args.ssh, args.base, archive, manifest_path,
                build_id=meta["build_id"], health_url=args.health_url, remote_python=args.remote_python,
            )
            if args.dry_run:
                print(json.dumps({"dry_run": True, "build_id": meta["build_id"], "commands": commands}, indent=2))
                return 0
            for cmd in commands:
                subprocess.run(cmd, check=True)
            print(json.dumps({"deployed": True, "ssh": args.ssh, "base": args.base, "build_id": meta["build_id"]}, indent=2))
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
