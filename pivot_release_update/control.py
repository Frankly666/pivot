"""One-update controller outside released code. Nonces/sequence/bytes never come from UI."""
from collections.abc import Callable
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
from tempfile import NamedTemporaryFile
from threading import Event, Lock, RLock, Thread
from time import monotonic
from uuid import uuid4

from .discovery import Finding, PluginContract, ReleaseDiscovery, ReleasePreview
from .manifest import Manifest, UpdateError, authenticate, canonical_json, digest, native_source
from .notes import NOTES_PATH, read_notes
from .supervisor import ReleaseSupervisor, _sync_dir

RELEASE_BASIS = "pivot_app/release_base.json"
SLOT_ROOTS = frozenset("pivot_app pivot_ai pivot_ledger pivot_loop pivot_tools pivot_im".split())
TERMINAL = frozenset("installed rolled_back failed cancelled uncertain".split())


class Cancelled(UpdateError):
    pass


@dataclass(frozen=True)
class Inventory:
    base_sha256: str
    plugins: tuple[PluginContract, ...]
    pins: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Candidate:
    view: ReleasePreview
    manifest: Manifest
    inventory: Inventory
    notes: dict


@dataclass(frozen=True)
class Confirmation:
    binding: str
    installation: str
    current: str
    candidate: Candidate


@dataclass(frozen=True)
class Progress:
    operation_id: str
    revision: int
    current_build: str
    target_build: str
    phase: str
    received_bytes: int | None = None
    signed_total_bytes: int | None = None
    reason: str | None = None


class Journal:
    def __init__(self, path: Path):
        parent = path.parent
        info = parent.stat()
        if (not path.is_absolute() or parent.resolve() != parent or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise UpdateError("unprotected journal directory")
        self.path = path

    def read(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return None
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= 8192):
                raise UpdateError("unprotected operation journal")
            return Progress(**json.loads(os.read(fd, 8193)))
        finally:
            os.close(fd)

    def write(self, progress):
        with NamedTemporaryFile(dir=self.path.parent, prefix=".progress-", delete=False) as out:
            temporary = Path(out.name)
            try:
                out.write(canonical_json(asdict(progress)))
                out.flush()
                os.fsync(out.fileno())
                os.replace(temporary, self.path)
                _sync_dir(self.path.parent)
            finally:
                temporary.unlink(missing_ok=True)


class ReleaseController:
    def __init__(self, *, supervisor: ReleaseSupervisor, source, key: bytes | None, platform: tuple,
                 ready: Callable, inventory: Callable, validate_slot: Callable,
                 validate_boot: Callable, journal: Journal, now: Callable):
        self.supervisor, self.source, self.key, self.platform = supervisor, source, key, platform
        self.ready, self.inventory, self.validate_slot, self.validate_boot = ready, inventory, validate_slot, validate_boot
        self.journal, self.now = journal, now
        self.progress = journal.read()
        self._gate, self._check = RLock(), Lock()
        self.view = ReleasePreview(supervisor.status().current, "unchecked")
        self.candidate = None
        self.confirmations = {}
        self.active = self.cancelled = self.admitted = False
        self._next = 0.0
        # Publishing a stable release can wake the controller over its local
        # control socket. The timed poll remains a recovery fallback.
        self._wake = Event()

    def _assess(self, state, signed):
        manifest = (self.source.authenticate(*signed, now=self.now()) if native_source(self.source, self.key)
                    else authenticate(*signed, self.key, now=self.now()))
        discover = ReleaseDiscovery(current=state.current, source=self.source, public_key=self.key,
                                    platform=self.platform, high_water=state.high_water, ready=self.ready, now=self.now)
        try:
            current = self.inventory()
            if not isinstance(current, Inventory):
                raise UpdateError("no verified runtime/plugin inventory")
            digest(current.base_sha256)
            for _, ref in current.pins:
                digest(ref)
        except (OSError, UpdateError):
            current = None
        view = discover.check(current.plugins if current is not None else None, signed=signed)
        if view.state != "available":
            return view, None
        assert current is not None  # discovery cannot permit unknown continuity
        files = dict(manifest.files)

        def block(code):
            return ReleasePreview(view.current, "blocked", view.target, view.checked_at, view.valid_until,
                                  (Finding(code),)), None

        if len(manifest.release.build_id) != 40 or any(c not in "0123456789abcdef" for c in manifest.release.build_id):
            return block("release_identity_conflict")
        if (any(path.startswith("plugins/") for path in files)
                or not {f"{root}/__init__.py" for root in SLOT_ROOTS} <= files.keys()
                or not any(p.startswith("frontend/dist/assets/") and p.endswith(".js") for p in files)):
            return block("release_files_incomplete")
        try:
            raw = self.source.read_compatibility(files[RELEASE_BASIS])
            if raw != canonical_json({"v": 1, "base_sha256": current.base_sha256}) \
                    or hashlib.sha256(raw).hexdigest() != files[RELEASE_BASIS]:
                raise UpdateError("incompatible runtime foundation")
        except (KeyError, OSError, UpdateError):
            return block("release_base_incompatible")
        try:
            notes = read_notes(self.source.read_notes(files[NOTES_PATH]), files[NOTES_PATH], manifest.release)
        except (KeyError, OSError, UpdateError):
            return block("notes_unverified")
        return view, Candidate(view, manifest, current, notes)

    def refresh(self, *, force: bool = False):
        with self._gate:
            if self.active or (not force and monotonic() < self._next) or not self._check.acquire(blocking=False):
                return
            self._next = monotonic() + (0 if force else 10)
        backoff = 0
        try:
            try:
                state = self.supervisor.status()
                if self.ready():
                    view, candidate = self._assess(
                        state, self.source.read_manifest(force=force)
                        if native_source(self.source, self.key) else self.source.read_manifest())
                else:
                    view, candidate = ReleasePreview(state.current, "unconfigured"), None
            except (OSError, ValueError, UpdateError):
                view, candidate, backoff = ReleasePreview(self.view.current, "unchecked"), None, 60
            with self._gate:
                if not self.active:
                    if candidate != self.candidate:
                        # Superseded candidates must not revive old confirmations.
                        self.confirmations.clear()
                    self.view, self.candidate = view, candidate
                    self._next = max(self._next, monotonic() + backoff)
        finally:
            self._check.release()

    def wake(self):
        """Request an immediate metadata check without waiting for the timer."""
        self._wake.set()

    def refresh_now(self):
        self.refresh(force=True)
        return self.read()

    def poll(self, stop: Event, interval=300):
        if interval < 60:
            raise UpdateError("overfrequent release polling")
        while not stop.is_set():
            self.refresh()
            self._wake.wait(interval)
            self._wake.clear()

    def read(self):
        with self._gate:
            view, candidate = self.view, self.candidate
            if view.valid_until and self.now() >= view.valid_until:
                view, candidate = ReleasePreview(view.current, "unchecked"), None
            return {**view.dto(), "managed": True, "notes": candidate.notes if candidate else None,
                    "operation": asdict(self.progress) if self.progress else None}

    def check(self, binding):
        with self._gate:
            result = self.read()
            result["confirmation"] = None
            if self.active or self.progress and self.progress.phase == "uncertain":
                return result
            if result["state"] == "unchecked" and monotonic() >= self._next:
                Thread(target=self.refresh, name="pivot-update-check", daemon=True).start()
            if self.candidate is None or result["state"] != "available":
                return result
            state = self.supervisor.status()
            if self.candidate.view.current != state.current:
                return result
            nonce = secrets.token_urlsafe(24)
            if len(self.confirmations) >= 16:
                self.confirmations.pop(next(iter(self.confirmations)))
            self.confirmations[nonce] = Confirmation(binding, state.install_id, state.current.build_id, self.candidate)
            result["confirmation"] = nonce
            return result

    def confirm(self, nonce, binding):
        with self._gate:
            plan = self.confirmations.get(nonce)
            if plan is None or not secrets.compare_digest(plan.binding, binding) or plan.candidate != self.candidate \
                    or self.now() >= plan.candidate.view.valid_until:
                raise UpdateError("stale, unknown or already consumed release confirmation")
            if self.active or self.progress and self.progress.phase == "uncertain":
                raise UpdateError("an update still owns the installation")
            op = Progress(uuid4().hex, 1, plan.current, plan.candidate.manifest.release.build_id, "submitting")
            self.journal.write(op)
            self.confirmations.clear()
            self.progress, self.active, self.admitted, self.cancelled = op, True, False, False
            try:
                Thread(target=self._apply, args=(plan, op.operation_id), name="pivot-release", daemon=False).start()
            except RuntimeError as error:
                self.active = False
                self._record("failed", reason="controller_busy")
                raise UpdateError("could not admit update") from error
            return self.read()

    def cancel(self, op):
        with self._gate:
            if (not self.active or self.progress.operation_id != op or self.admitted
                    or self.progress.phase not in {"submitting", "download", "verify"}):
                raise UpdateError("operation is no longer cancellable without a service transition")
            self.cancelled = True
            return self.read()

    def _record(self, phase, received=None, total=None, *, reason=None):
        with self._gate:
            if self.cancelled and phase not in TERMINAL:
                raise Cancelled("owner cancelled before service mutation")
            p = self.progress
            if (phase == p.phase == "download" and received is not None and received != total
                    and received - (p.received_bytes or 0) < 1 << 20):
                return
            new = Progress(p.operation_id, p.revision + 1, p.current_build, p.target_build,
                           phase, received, total, reason)
            self.journal.write(new)
            self.progress = new

    @staticmethod
    def _outcome(state, op):
        current = state.operation
        if current is not None and current.id == op:
            return current.phase if current.phase in {"installed", "rolled_back"} else "uncertain"
        return "failed"

    def recover(self):
        with self._gate:
            if self.active:
                raise UpdateError("operation already owns controller")
            try:
                state = self.supervisor.recover()
            except (OSError, UpdateError):
                if self.progress:
                    self._record("uncertain", reason="recovery_unconfirmed")
                return
            if self.progress and self.progress.phase not in TERMINAL - {"uncertain"}:
                outcome = self._outcome(state, self.progress.operation_id)
                # An uncertain operation is released only on positive durable evidence.
                if self.progress.phase != "uncertain" or outcome in {"installed", "rolled_back"}:
                    self._record(outcome, reason="interrupted")
            self.view, self.candidate = ReleasePreview(state.current, "unchecked"), None

    def _apply(self, plan, op):
        phase, reason = "failed", "release_recheck_failed"
        try:
            self._record("submitting")
            state = self.supervisor.status()
            if (state.install_id, state.current.build_id) != (plan.installation, plan.current) \
                    or not self.ready() or self.now() >= plan.candidate.view.valid_until:
                raise UpdateError("installation or confirmation changed")
            signed = (self.source.read_manifest(force=True) if native_source(self.source, self.key)
                      else self.source.read_manifest())
            view, candidate = self._assess(state, signed)
            old = plan.candidate
            if (view.state != "available" or candidate is None
                    or (candidate.manifest, candidate.inventory, candidate.notes)
                    != (old.manifest, old.inventory, old.notes)):
                raise UpdateError("signed evidence, notes or compatibility changed")
            state = self.supervisor.apply(*signed, operation_id=op, observer=_Operation(self, candidate))
            phase, reason = self._outcome(state, op), state.operation.reason
        except Cancelled:
            phase, reason = "cancelled", None
        except Exception:
            try:
                state = self.supervisor.status()
                phase = self._outcome(state, op)
                if phase == "uncertain":
                    reason = "activation_unconfirmed"
                elif self.progress.phase != "submitting":
                    reason = "release_verification_failed"
            except Exception:
                phase, reason = "uncertain", "recovery_unconfirmed"
        finally:
            with self._gate:
                try:
                    self._record(phase, reason=reason)
                    self.view = ReleasePreview(self.supervisor.status().current, "unchecked")
                finally:
                    self.active = self.admitted = False
                    self.candidate = None
                    self._next = 0.0


class _Operation:
    def __init__(self, handler, candidate):
        self.handler, self.candidate = handler, candidate

    def progress(self, phase, received=None, total=None):
        self.handler._record(phase, received, total)

    def admit(self, manifest, payload):
        manager = self.handler
        manager.validate_slot(manifest, payload, self.candidate.inventory)
        with manager._gate:
            if manager.cancelled:
                raise Cancelled("owner cancelled before service mutation")
            if (manager.now() >= manifest.expires_at
                    or manager.inventory() != self.candidate.inventory):
                raise UpdateError("runtime or plugin evidence changed while staging")
            manager.admitted = True

    def before_activation(self, manifest):
        self.handler.validate_boot(manifest.release, self.candidate.inventory)
        if self.handler.now() >= manifest.expires_at:
            raise UpdateError("staged release expired before activation")
