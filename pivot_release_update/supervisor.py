"""Offline release supervisor kernel. Only the trusted host adapter controls processes."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import BinaryIO, Literal, Protocol
import uuid

from .artifact import stage_archive
from .manifest import Manifest, Release, UpdateError, authenticate, native_source, token, version_order

Phase = Literal["prepared", "activating", "installed", "rolled_back"]
TERMINAL = {"installed", "rolled_back"}


@dataclass(frozen=True)
class Health:
    build_id: str
    boot_id: str
    schema: str
    assets_ok: bool
    database_ok: bool
    writes_enabled: bool


class HostAdapter(Protocol):
    """The trusted adapter proves maintenance mode and sole ownership of service writes.

    All mutations must use the host controller's own release IDs/capability, not
    arbitrary commands. Return only after process transitions are acknowledged
    and before recovery lease expires; stop/release/recover are idempotent.
    A failed or uncertain health probe must raise, never return None. None
    proves that the specific process is absent, not merely unreachable.
    """

    def read(self, release: Release) -> Health | None: ...
    def quiesce(self, release: Release) -> None: ...
    def stop(self, release: Release) -> None: ...
    def start_maintenance(self, release: Release) -> Health: ...
    def activate(self, release: Release, boot_id: str) -> None: ...
    def restore(self, release: Release) -> Health: ...


class TransitionObserver(Protocol):
    def progress(self, phase: str, received: int | None = None, total: int | None = None) -> None: ...
    def admit(self, manifest: Manifest, payload: Path) -> None: ...
    def before_activation(self, manifest: Manifest) -> None: ...


class Source(Protocol):
    """Configured by the host outside the Web app; no request chooses a URL."""

    def open_archive(self, manifest: Manifest) -> AbstractContextManager[BinaryIO]: ...


@dataclass(frozen=True)
class Operation:
    id: str
    fingerprint: str
    old: Release
    target: Release
    old_boot: str
    phase: Phase
    candidate_boot: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class State:
    install_id: str
    current: Release
    previous: Release | None
    high_water: int
    operation: Operation | None


class ReleaseSupervisor:
    """The updater is outside the current directory and uses an exclusive installation lock."""

    def __init__(
        self, root: Path, *, install_id: str, public_key: bytes | None, host_os: str, arch: str,
        source: Source, adapter: HostAdapter, now: Callable[[], datetime], sharing_gid: int | None = None,
    ) -> None:
        self._root = root
        self._install_id = token(install_id)
        self._key = public_key
        self._os = host_os
        self._arch = arch
        self._source = source
        self._adapter = adapter
        self._now, self._sharing_gid = now, sharing_gid

    def _layout(self) -> None:
        root = self._root
        try:
            if not root.is_absolute() or root.resolve(strict=True) != root:
                raise UpdateError("release directory must not be a symlink")
            device = root.stat().st_dev
            for path in (root, root / "releases"):
                info = path.lstat()
                mode = 0o710 if self._sharing_gid is not None else 0o700
                if (
                    not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != mode
                    or info.st_uid != os.getuid() or info.st_dev != device
                    or self._sharing_gid is not None and info.st_gid != self._sharing_gid
                ):
                    raise UpdateError("release directories are not private and on one volume")
        except OSError as exc:
            raise UpdateError("managed release layout unavailable") from exc

    @contextmanager
    def _lock(self) -> Iterator[None]:
        self._layout()
        path = self._root / "lock"
        try:
            fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        except OSError as exc:
            raise UpdateError("managed release lock is not provisioned") from exc
        try:
            _own_file(os.fstat(fd))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise UpdateError("another update or recovery is already running") from exc
            yield
        finally:
            os.close(fd)

    def _read(self) -> State:
        path = self._root / "state.json"
        try:
            _own_file(path.lstat())
            data = json.loads(path.read_bytes())
            raw = data["operation"]
            if raw:
                raw["old"] = Release(**raw["old"])
                raw["target"] = Release(**raw["target"])
            state = State(
                token(data["install_id"]),
                Release(**data["current"]),
                Release(**data["previous"]) if data["previous"] else None,
                data["high_water"],
                Operation(**raw) if raw else None,
            )
        except (TypeError, ValueError, KeyError, OSError) as exc:
            raise UpdateError("managed release state unavailable") from exc
        if state.install_id != self._install_id:
            raise UpdateError("managed installation identity changed")
        return state

    def _save(self, state: State) -> None:
        root = self._root
        out = NamedTemporaryFile("w", dir=root, prefix=".state-", delete=False)
        temporary = Path(out.name)
        try:
            with out:
                json.dump(asdict(state), out, sort_keys=True, separators=(",", ":"))
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, root / "state.json")
            _sync_dir(root)
        finally:
            temporary.unlink(missing_ok=True)

    def _path(self, release: Release) -> Path:
        return self._root / "releases" / token(release.build_id)

    def _selected(self) -> str:
        try:
            value = os.readlink(self._root / "current")
        except OSError as exc:
            raise UpdateError("managed current link missing") from exc
        match = re.fullmatch(r"releases/([a-zA-Z0-9][a-zA-Z0-9._-]{0,95})", value)
        if match is None:
            raise UpdateError("current link points outside managed releases")
        return match[1]

    def _select(self, release: Release) -> None:
        target = self._path(release)
        info = target.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_dev != self._root.stat().st_dev:
            raise UpdateError("release directory not managed")
        temp = self._root / f".current-{uuid.uuid4().hex}"
        try:
            temp.symlink_to(f"releases/{release.build_id}")
            os.replace(temp, self._root / "current")
            _sync_dir(self._root)
        finally:
            temp.unlink(missing_ok=True)

    def _stage(self, manifest: Manifest, admitted: State, observer: TransitionObserver | None) -> None:
        dest = self._path(manifest.release)
        if dest.exists() or dest.is_symlink():
            raise UpdateError("immutable build directory already exists")
        directory = dest.parent
        with TemporaryDirectory(prefix=".stage-", dir=directory) as temporary:
            path = Path(temporary)
            payload = path / "payload"
            if observer is not None:
                observer.progress("download", 0, manifest.archive_size)
            with self._source.open_archive(manifest) as source:
                stage_archive(source, manifest, path / "archive.tar", payload,
                              received=(lambda count, total: observer.progress("download", count, total))
                              if observer is not None else None,
                              verifying=(lambda: observer.progress("verify")) if observer is not None else None)
            # Make the package durable before the journal can refer to it.
            for name, _ in manifest.files:
                with (payload / name).open("rb") as file:
                    os.fsync(file.fileno())
            for sub, _, _ in os.walk(payload, topdown=False):
                _sync_dir(Path(sub))
            if observer is not None:
                observer.admit(manifest, payload)
            if self._sharing_gid is not None:
                for sub, _, files in os.walk(payload, topdown=False):
                    folder = Path(sub)
                    os.chown(folder, -1, self._sharing_gid)
                    folder.chmod(0o750)
                    for name in files:
                        file = folder / name
                        os.chown(file, -1, self._sharing_gid)
                        file.chmod(0o640)
                    _sync_dir(folder)
            self._save(admitted)
            os.rename(payload, dest)
            _sync_dir(directory)

    @staticmethod
    def _healthy(report: Health | None, release: Release, *, writing: bool, boot: str | None = None) -> bool:
        return (
            report is not None and report.build_id == release.build_id and bool(report.boot_id)
            and report.schema == release.schema and report.assets_ok is True and report.database_ok is True
            and report.writes_enabled is writing and (boot is None or report.boot_id == boot)
        )

    def _compatible(self, manifest: Manifest, state: State) -> None:
        target = manifest.release
        if (manifest.os, manifest.arch, manifest.updater_protocol) != (self._os, self._arch, 1):
            raise UpdateError("release platform or updater protocol incompatible")
        if target.schema != state.current.schema or target.worker_protocol != state.current.worker_protocol:
            raise UpdateError("schema or Worker protocol requires a separate migration")
        if target.sequence <= max(state.high_water, state.current.sequence):
            raise UpdateError("release sequence is not newer than the accepted high-water mark")
        if version_order(target.version) <= version_order(state.current.version) or target.build_id == state.current.build_id:
            raise UpdateError("release must identify a new version and build")

    def status(self) -> State:
        """Read durable status. An activating phase is not success."""
        self._layout()
        return self._read()

    def apply(self, raw: bytes, signature: bytes, *, operation_id: str,
              observer: TransitionObserver | None = None) -> State:
        manifest = (self._source.authenticate(raw, signature, now=self._now(), apply=True)
                    if native_source(self._source, self._key)
                    else authenticate(raw, signature, self._key, now=self._now()))
        operation_id = token(operation_id)
        with self._lock():
            state = self._read()
            if state.operation:
                if state.operation.id == operation_id:
                    if state.operation.fingerprint != manifest.fingerprint:
                        raise UpdateError("operation already identifies a different release")
                    return self._recover(state)
                if state.operation.phase not in TERMINAL:
                    raise UpdateError("an unfinished operation requires recovery")
            self._compatible(manifest, state)
            old = state.current
            before = self._adapter.read(old)
            if self._selected() != old.build_id or not self._healthy(before, old, writing=True):
                raise UpdateError("cannot prove which healthy version owns service writes")
            assert before is not None
            op = Operation(operation_id, manifest.fingerprint, old, manifest.release, before.boot_id, "prepared")
            state = replace(state, operation=op, high_water=manifest.release.sequence)
            self._stage(manifest, state, observer)
            try:
                if observer is not None:
                    observer.progress("drain")
                self._adapter.quiesce(old)
                stopped = self._adapter.read(old)
                if stopped is not None and stopped.writes_enabled:
                    raise UpdateError("old service still admits writes")
                if observer is not None:
                    observer.progress("restart")
                self._adapter.stop(old)
                if self._adapter.read(old) is not None:
                    raise UpdateError("old service not stopped")
                self._select(op.target)
                report = self._adapter.start_maintenance(op.target)
                if observer is not None:
                    observer.progress("validate")
                if (
                    not self._healthy(report, op.target, writing=False)
                    or report.boot_id == op.old_boot or self._adapter.read(old) is not None
                ):
                    raise UpdateError("candidate health, build, ownership or boot could not be proven")
                if observer is not None:
                    observer.before_activation(manifest)
                if native_source(self._source, self._key):
                    self._source.assert_current(manifest)
            except Exception:
                # No business mutation can be admitted while in prepared/maintenance.
                return self._rollback(state, op, reason="handoff_or_candidate_not_ready")

            # From here on recovery must never activate the old build: the new
            # service may already have admitted writes, even if the reply was lost.
            state = replace(state, operation=replace(op, phase="activating", candidate_boot=report.boot_id))
            self._save(state)
            return self._recover(state)

    def recover(self) -> State:
        with self._lock():
            return self._recover(self._read())

    def _recover(self, state: State) -> State:
        op = state.operation
        if op is None or op.phase in TERMINAL:
            return state
        if op.phase == "prepared":
            return self._rollback(state, op, reason="interrupted_before_activation")
        if (
            op.phase != "activating" or not op.candidate_boot
            or self._selected() != op.target.build_id or self._adapter.read(op.old) is not None
        ):
            raise UpdateError("cannot establish sole ownership for committed activation")
        current = self._adapter.read(op.target)
        if self._healthy(current, op.target, writing=False, boot=op.candidate_boot):
            self._adapter.activate(op.target, op.candidate_boot)
            current = self._adapter.read(op.target)
        if not self._healthy(current, op.target, writing=True, boot=op.candidate_boot):
            raise UpdateError("activation still unconfirmed; previous version will not be started")
        result = replace(state, current=op.target, previous=op.old, operation=replace(op, phase="installed"))
        self._save(result)
        return result

    def _rollback(self, state: State, op: Operation, *, reason: str) -> State:
        if self._selected() not in (op.old.build_id, op.target.build_id):
            raise UpdateError("unrecognized current release; cannot roll back")
        try:
            candidate = self._adapter.read(op.target)
        except UpdateError:
            stop = getattr(self._adapter, "stop_maintenance", None)
            if stop is None:
                raise
            stop(op.target)
            candidate = self._adapter.read(op.target)
        if candidate is not None and candidate.writes_enabled:
            raise UpdateError("candidate may have admitted writes; manual recovery required")
        if candidate is not None:
            self._adapter.stop(op.target)
        if self._adapter.read(op.target) is not None:
            raise UpdateError("candidate not stopped; previous version remains offline")
        self._select(op.old)
        current = self._adapter.restore(op.old)
        if not self._healthy(current, op.old, writing=True):
            raise UpdateError("previous version did not recover; manual recovery required")
        result = replace(state, operation=replace(op, phase="rolled_back", reason=reason))
        self._save(result)
        return result


def _sync_dir(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _own_file(info: os.stat_result) -> None:
    if (
        not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_uid != os.getuid() or info.st_nlink != 1
    ):
        raise UpdateError("release control file ownership or permissions invalid")
