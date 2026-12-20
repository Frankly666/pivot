"""Prime a new controller-owned Linux slot. Never start a unit, migrate, or publish."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace


# Independent administrator-reviewed controller checkout, never app_base/app.
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from pivot_release_update.github_native import pivot
from deploy.cloud_service import local, service_unit
from pivot_release_update.artifact import stage_archive
from pivot_release_update.control import RELEASE_BASIS, SLOT_ROOTS
from pivot_release_update.discovery import COMPAT_PATH, read_compatibility
from pivot_release_update.fence import Admission
from pivot_release_update.host import SystemdHost
from pivot_release_update.managed import NATIVE_SOURCE, UNIT_NAME, approved_profile, check_web_slot, release_source
from pivot_release_update.manifest import (UpdateError, canonical_json, digest, integer,
                                           strict_object)
from pivot_release_update.notes import NOTES_PATH, read_notes
from pivot_release_update.supervisor import State, _sync_dir


def ensure(ok, reason):
    if not ok:
        raise UpdateError(reason)


def _read(directory, name, limit=65536):
    with pivot.regular(directory / name, admin=True, maximum=limit) as (fd, info):
        raw = os.read(fd, limit + 1)
        ensure(len(raw) == info["size"] and pivot.sha(raw) == info["sha256"], "receipt changed")
        return raw


def _receipt(profile, args, now):
    """Admin copies only non-secret U1 records after first boot and checks the stopped unit."""
    def read(name, limit=65536):
        return _read(args.receipt, name, limit)

    raw = read("approval.json")
    ensure(pivot.sha(raw) == digest(args.approval_sha256), "installation approval changed")
    proof = json.loads(raw, object_pairs_hook=strict_object)
    ensure(isinstance(proof, dict) and proof.keys() == {
        "v", "profile_sha256", "instance", "manifest_sha256", "runtime_sha256", "schema", "worker_protocol",
    } and integer(proof["v"]) == 1 and proof["profile_sha256"] == args.profile_sha256
        and proof["instance"] == profile.installation and proof["schema"] == "0004",
        "wrong approved installation or schema")
    integer(proof["worker_protocol"])
    signed = read("manifest.json", pivot.MIB)
    ensure(pivot.sha(signed) == digest(proof["manifest_sha256"]), "unexpected first-install manifest")

    record_raw = read("installation.json")
    record = json.loads(record_raw, object_pairs_hook=strict_object)
    seal_raw = read("runtime.seal")
    pin = digest(proof["runtime_sha256"])
    ensure(pivot.sha(seal_raw) == pin, "wrong reviewed host runtime")
    seal = json.loads(seal_raw, object_pairs_hook=strict_object)
    ensure(seal["installation_sha256"] == pivot.sha(record_raw)
           and record["manifest_sha256"] == proof["manifest_sha256"]
           and record["mode"] == "intranet-http" and record["origin"] == profile.public_origin
           and len({integer(record["ingress_uid"]), profile.controller_uid, profile.app_uid}) == 3,
           "wrong host or installation record")
    snapshot = SimpleNamespace(github_stable=True, build_commit=record["build"], build_tree=record["tree"],
                               bootstrap_sha256=seal["bootstrap"])
    first = pivot.inspect(signed, record["version"], now, snapshot=snapshot)
    ensure(integer(record["sequence"]) == first["sequence"], "unexpected first-install sequence")
    app = profile.app_base.stat()
    ensure(app.st_uid == profile.app_uid and stat.S_IMODE(app.st_mode) == 0o700 and app.st_gid > 0
           and pivot.matches(r"/[a-zA-Z0-9_./-]+", str(profile.app_base)), "invalid private app home")
    unit = service_unit(profile.app_base, profile.app_uid, app.st_gid, pin,
                        guard_python=seal["source"],
                        managed=(args.profile, args.profile_sha256))
    index = read(pivot.INDEX, pivot.MIB)
    bundle = read(pivot.BUNDLE, 2*pivot.MIB)
    doc = pivot.verified_index(profile, index, bundle,
                               expected=(record["version"], record["build"], record["tree"]))
    pivot.compare_projection(first, doc)
    ensure(doc["foundation"]["base_sha256"] == profile.base_digest, "wrong runtime layer")
    return first, proof, unit.encode("ascii"), (index, bundle)


def _paired(source, profile, first, proof, now, expected):
    signed = source.read_manifest(force=True)
    ensure(signed == expected, "official version or provenance changed since install")
    manifest = source.authenticate(*signed, now=now)
    release = manifest.release
    ensure((manifest.os, manifest.arch, manifest.updater_protocol) == ("linux", "amd64", 1)
           and (release.version, release.build_id, release.sequence, release.schema, release.worker_protocol) ==
           (first["version"], first["build_id"], first["sequence"], proof["schema"], proof["worker_protocol"]),
           "stable feed does not describe the approved first installation")
    # The independently signed snapshot has a wider foundation than a Web update.
    # Its executable overlay must be exactly the same, not merely share a commit label.
    files = dict(manifest.files)
    meta = {RELEASE_BASIS, COMPAT_PATH, NOTES_PATH}
    overlay = {p: h for p, h in first["files"].items()
               if p.split("/", 1)[0] in SLOT_ROOTS or p.startswith("frontend/dist/")}
    ensure(overlay.keys().isdisjoint(meta) and files.keys() == overlay.keys() | meta
           and all(files[p] == h for p, h in overlay.items()), "installation and update payloads differ")
    base = source.read_compatibility(files[RELEASE_BASIS])
    ensure(base == canonical_json({"v": 1, "base_sha256": profile.base_digest})
           and pivot.sha(base) == files[RELEASE_BASIS], "incompatible host foundation")
    read_compatibility(source.read_compatibility(files[COMPAT_PATH]), files[COMPAT_PATH], release.build_id)
    read_notes(source.read_notes(files[NOTES_PATH]), files[NOTES_PATH], release)
    return manifest


def _save(path, data, group=None):
    with path.open("xb") as out:
        if group is not None:
            os.fchown(out.fileno(), -1, group)
        os.fchmod(out.fileno(), 0o640 if group is not None else 0o600)
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _share(path, group, mode):
    os.chown(path, -1, group)
    path.chmod(mode)


def _prepare(path, source, manifest, profile, unit):
    release = manifest.release
    group = profile.sharing_gid
    for name, mode in (("rpc", 0o750), ("releases", 0o710)):
        (path / name).mkdir(mode=0o700)
        _share(path / name, group, mode)
    controller = path / "controller"
    controller.mkdir(mode=0o700)
    _save(controller / UNIT_NAME, unit)
    _sync_dir(controller)
    _sync_dir(path / "rpc")
    payload = path / "releases" / release.build_id
    with source.open_archive(manifest) as stream:
        stage_archive(stream, manifest, path / "archive.tar", payload)
    check_web_slot(payload, release.build_id, dict(manifest.files))
    for folder, _, names in os.walk(payload, topdown=False):
        for name in names:
            file = Path(folder) / name
            _share(file, group, 0o640)
            with file.open("rb") as fd:
                os.fsync(fd.fileno())
        _share(Path(folder), group, 0o750)
        _sync_dir(Path(folder))
    _sync_dir(payload.parent)
    state = State(profile.installation, release, None, release.sequence, None)
    _save(path / "state.json", canonical_json(asdict(state)))
    (path / "current").symlink_to("releases/" + release.build_id)
    gate = Admission(profile.installation, release.build_id, secrets.token_hex(16), "active",
                     release.version, release.schema)
    _save(path / "admission.json", canonical_json(asdict(gate)), group)
    _sync_dir(path)


def _commit(path, root):
    # Keep the supervisor lock held until the last, app-visible admission is durable.
    # A partial staging tree has no admission; it may only be quarantined, not reused.
    with (root / "lock").open("xb") as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ensure(set(root.iterdir()) == {path, root / "lock"}, "release root changed")
        for name in ("releases", "controller", "rpc", "state.json", "current"):
            (path / name).rename(root / name)
        _sync_dir(root)
        gate = root / "admission.json"
        (path / "admission.json").rename(gate)
        try:
            _sync_dir(root)
        except BaseException:
            gate.unlink()
            raise


def initialize(args):
    now = lambda: datetime.now(timezone.utc)
    profile = approved_profile(args.profile, args.profile_sha256)
    ensure(profile.source == NATIVE_SOURCE and profile.controller_uid == os.getuid() == os.geteuid() > 0,
           "requires the separately approved GitHub controller identity")
    host = SystemdHost(profile)
    root = profile.release_root
    info = root.stat()
    ensure(info.st_uid == profile.controller_uid and info.st_gid == profile.sharing_gid
           and stat.S_IMODE(info.st_mode) == 0o710 and root.is_dir()
           and root.resolve(strict=True) == root and not root.is_relative_to(profile.app_base)
           and not profile.app_base.is_relative_to(root), "requires an independent 0710 controller directory")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ensure(os.path.samestat(os.fstat(fd), info) and not any(root.iterdir()) and host._pid() is None,
               "requires a new empty directory and stopped original unit")
        first, proof, unit, expected = _receipt(profile, args, now())
        source = release_source(profile, now=now)
        manifest = _paired(source, profile, first, proof, now(), expected)
        with TemporaryDirectory(dir=root, prefix=".initial-") as scratch:
            path = Path(scratch)
            _prepare(path, source, manifest, profile, unit)
            ensure(approved_profile(args.profile, args.profile_sha256) == profile
                   and _receipt(profile, args, now()) == (first, proof, unit, expected)
                   and _paired(source, profile, first, proof, now(), expected) == manifest
                   and os.path.samestat(root.stat(), info) and host._pid() is None,
                   "approval, release, root or unit changed while staging")
            if not args.check:
                _commit(path, root)
    finally:
        os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--profile-sha256", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--approval-sha256", required=True)
    parser.add_argument("--check", action="store_true", help="verify and discard the staged payload")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        initialize(args)
    except (UpdateError, pivot.Blocked, local.Blocked, OSError, ValueError, KeyError, TypeError,
            AttributeError, RecursionError, OverflowError, IndexError, subprocess.SubprocessError) as exc:
        print(f"Initial slot refused ({type(exc).__name__}); do not start managed service.", file=sys.stderr)
        return 2
    print("Checked only; no slot installed." if args.check else
          "Initial slot and unit draft prepared. No unit installed or started; verify managed readiness separately.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
