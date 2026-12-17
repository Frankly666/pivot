"""Prepare, independently approve and verify Pivot's one-repository stable releases.

No command imports a private key or writes to GitHub. Only plan-promotion and
verify-promoted perform read-only HTTPS requests.
"""
from __future__ import annotations

import argparse
from base64 import b64encode
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
from tempfile import TemporaryDirectory, TemporaryFile
from urllib.parse import urlsplit
import ssl
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pivot_release_update.artifact import MAX_COMPATIBILITY, _copy_exact, stage_archive
from pivot_release_update.control import RELEASE_BASIS, SLOT_ROOTS
from pivot_release_update.discovery import COMPAT_PATH, read_compatibility
from pivot_release_update.managed import check_web_slot
from pivot_release_update.manifest import (
    KEYS, MAX_ARCHIVE, MAX_FILES, MAX_MANIFEST, Manifest, Release, UpdateError,
    authenticate, canonical_json, digest, integer, stamp, strict_object, token,
    validate_path, version_order,
)
from pivot_release_update.notes import MAX_NOTES, NOTES_PATH, read_notes
from scripts import pivot_first_asset as first

REPOSITORY = "Frankly666/pivot-agent-console"
REPOSITORY_ID = 1487027785
CHANNEL = "release-channel"
FEED_PATH = "stable/feed.json"
WORKFLOW = ".github/workflows/tag-candidate.yml"
RUN_FIELDS = "build_run run_attempt git_ref ref_type event workflow_ref workflow_sha".split()
RAW = "https://raw.githubusercontent.com"
API = "https://api.github.com"
FEED_LIMIT = 512 << 10
APPROVAL_LIMIT = 32 << 10
META_LIMIT = 256 << 10
BUILD_PURPOSE = "pivot-linux-amd64-build"
TEST_BUILD_PURPOSE = "pivot-synthetic-test-build"
APPROVAL_PURPOSE = "pivot-public-stable-approval"
TEST_APPROVAL_PURPOSE = "pivot-synthetic-test-approval"
SUBJECT_PURPOSE = "pivot-stable-release-subject"
EXTRA = {
    "compatibility.json": (COMPAT_PATH, MAX_COMPATIBILITY),
    "foundation.json": (RELEASE_BASIS, MAX_COMPATIBILITY),
    "notes.json": (NOTES_PATH, MAX_NOTES),
}
MUTATION = (
    "mutation PromotePivot($input:CreateCommitOnBranchInput!){"
    "createCommitOnBranch(input:$input){commit{oid parents(first:2){nodes{oid}}} ref{name target{oid}}}}"
)


def require(ok, problem):
    if not ok:
        raise UpdateError(problem)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def oid(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value), "expected a full Git SHA")
    return value


def instant(now):
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_file(path: Path, maximum: int) -> bytes:
    with open(path, "rb", opener=_regular_open) as stream:
        raw = stream.read(maximum + 1)
    require(0 < len(raw) <= maximum, f"empty or oversized release input: {path.name}")
    return raw


def _regular_open(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise UpdateError("release inputs must be independent regular files")
    return fd


def obj(raw, fields=None):
    try:
        parsed = json.loads(raw, object_pairs_hook=strict_object)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise UpdateError("invalid release JSON") from error
    require(isinstance(parsed, dict) and raw == canonical_json(parsed), "release JSON must be canonical")
    if fields is not None:
        require(set(parsed) == set(fields.split()), "unexpected release JSON fields")
    return parsed


def v1(parsed):
    require(type(parsed.get("v")) is int and parsed["v"] == 1, "unsupported publisher format")


def git(repo, *args):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
           "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    result = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=env, check=False, timeout=45)
    require(result.returncode == 0, "approved source objects are missing or not locally readable")
    return result.stdout


def git_id(repo, commit):
    commit = oid(commit)
    head = git(repo, "rev-parse", "HEAD").decode().strip()
    require(head == commit and git(repo, "cat-file", "-t", commit) == b"commit\n", "checkout is not the pinned commit")
    require(not git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=no"), "tracked checkout is dirty")
    return oid(git(repo, "rev-parse", commit + "^{tree}").decode().strip())


def source_files(repo, commit):
    entries = git(repo, "ls-tree", "-r", "-z", commit, "--", *sorted(SLOT_ROOTS)).split(b"\0")[:-1]
    require(len(entries) <= MAX_FILES, "too many tracked files")
    total = 0
    files = {}
    for entry in entries:
        header, raw_path = entry.split(b"\t", 1)
        mode, kind, blob = header.decode("ascii").split()
        name = raw_path.decode("ascii")
        validate_path(name)
        require(name not in {item[0] for item in EXTRA.values()}, "generated release metadata must not shadow source")
        require(kind == "blob" and mode in {"100644", "100755"} and "__pycache__" not in name.split("/")
                and not name.endswith(".pyc"), "non-regular tracked source or a compiled Python cache")
        total += int(git(repo, "cat-file", "-s", oid(blob)))
        require(total <= MAX_ARCHIVE, "tracked application too large")
        files[name] = git(repo, "cat-file", "blob", blob)
    require({f"{root}/__init__.py" for root in SLOT_ROOTS} <= files.keys()
            and "pivot_app/main.py" in files, "incomplete tracked application roots")
    return files


def web_files(repo):
    root = (repo / "frontend/dist").absolute()
    require(root.resolve(strict=True) == root and root.is_dir(), "expected a physical frontend/dist")
    out, total = {}, 0
    for child in sorted(root.rglob("*")):
        info = child.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        name = child.relative_to(repo.absolute()).as_posix()
        validate_path(name)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not name.endswith(".map"),
                "frontend dist contains a link, special file or source map")
        require(name == "frontend/dist/index.html" or name.startswith(("frontend/dist/assets/", "frontend/dist/images/")),
                "frontend dist contains an unserved path")
        total += info.st_size
        require(total <= MAX_ARCHIVE and len(out) < MAX_FILES, "frontend dist too large")
        with open(child, "rb", opener=_regular_open) as stream:
            data = stream.read(info.st_size + 1)
        require(len(data) == info.st_size, "frontend changed during measurement")
        out[name] = data
    require("frontend/dist/index.html" in out, "missing compiled frontend index")
    return out


def file_table(files):
    return {name: sha(raw) for name, raw in files.items()}


def build_invocation(record, commit, version):
    values = {name: record.get(name) for name in RUN_FIELDS}
    integer(values["build_run"])
    integer(values["run_attempt"])
    ref = "refs/tags/v" + version
    require((values["git_ref"], values["ref_type"], values["event"], values["workflow_ref"],
             values["workflow_sha"]) == (ref, "tag", "push", f"{REPOSITORY}/{WORKFLOW}@{ref}", commit),
            "build evidence must identify the exact protected tag workflow and attempt")
    return values


def web_identity(repo, commit, version, invocation, *, purpose=BUILD_PURPOSE):
    version_order(version)
    tree = git_id(repo, commit)
    files = web_files(repo)
    check_web_slot(repo.absolute(), commit, file_table(files))
    lock = git(repo, "cat-file", "blob", f"{commit}:frontend/package-lock.json")
    return {
        "v": 1, "purpose": purpose, "repository": REPOSITORY, "repository_id": REPOSITORY_ID,
        "commit": commit, "tree": tree, "tag": "v" + version, "version": version,
        "frontend_sha256": sha(canonical_json(file_table(files))), "lock_sha256": sha(lock),
        **build_invocation(invocation, commit, version),
    }, files


def build_receipt(raw):
    record = obj(raw, "v purpose repository repository_id commit tree tag version frontend_sha256 lock_sha256 "
                      + " ".join(RUN_FIELDS))
    v1(record)
    require((record["repository"], record["repository_id"]) == (REPOSITORY, REPOSITORY_ID), "wrong build repository")
    version_order(record["version"])
    require(record["tag"] == "v" + record["version"], "wrong build tag")
    oid(record["commit"])
    oid(record["tree"])
    digest(record["frontend_sha256"])
    digest(record["lock_sha256"])
    build_invocation(record, record["commit"], record["version"])
    return record


def verify_reproduction(review_repo, record, declared):
    """Independently rehash Git blobs and locally rebuilt dist; execute no candidate code."""
    commit = oid(record["commit"])
    require(git(review_repo, "rev-parse", "HEAD").decode().strip() == commit
            and git(review_repo, "cat-file", "-t", commit) == b"commit\n"
            and git(review_repo, "rev-parse", commit + "^{tree}").decode().strip() == record["tree"],
            "independent checkout is not the approved Git commit and tree")
    require(isinstance(declared, dict), "release file table is missing")
    generated = {path for path, _ in EXTRA.values()}
    product = {name: hashed for name, hashed in declared.items()
               if name.split("/", 1)[0] in SLOT_ROOTS and name not in generated}
    require(file_table(source_files(review_repo, commit)) == product,
            "signed product source differs from the approved Git tree")
    frontend = file_table(web_files(review_repo))
    packaged = {name: hashed for name, hashed in declared.items() if name.startswith("frontend/dist/")}
    lock = git(review_repo, "cat-file", "blob", f"{commit}:frontend/package-lock.json")
    require(frontend == packaged and sha(canonical_json(frontend)) == record["frontend_sha256"]
            and sha(lock) == record["lock_sha256"], "independent frontend build does not reproduce the signed build")
    check_web_slot(review_repo.absolute(), commit, frontend)


def put(path, payload):
    with path.open("xb") as stream:
        stream.write(payload)


def prepare(repo, spec_path, build_path, compatibility, notes, output, *, test_only=False):
    spec = obj(read_file(spec_path, APPROVAL_LIMIT),
               "v commit tree version sequence schema worker_protocol base_sha256 published_at expires_at")
    v1(spec)
    commit, version = oid(spec["commit"]), spec["version"]
    evidence = read_file(build_path, APPROVAL_LIMIT)
    record = build_receipt(evidence)
    purpose = TEST_BUILD_PURPOSE if test_only else BUILD_PURPOSE
    measured, frontend = web_identity(repo, commit, version, record, purpose=purpose)
    require(record == measured and oid(spec["tree"]) == record["tree"], "compiled output or build receipt mismatch")
    sequence = integer(spec["sequence"])
    release = Release(version, commit, sequence, token(spec["schema"]), integer(spec["worker_protocol"]))
    published, expires = stamp(spec["published_at"]), stamp(spec["expires_at"])
    require(published < expires <= published + timedelta(days=30), "invalid signed release lifetime")
    raw_compat = read_file(compatibility, MAX_COMPATIBILITY)
    raw_notes = read_file(notes, MAX_NOTES)
    read_compatibility(raw_compat, sha(raw_compat), commit)
    read_notes(raw_notes, sha(raw_notes), release)
    raw_base = canonical_json({"v": 1, "base_sha256": digest(spec["base_sha256"])})
    files = source_files(repo, commit) | frontend | {COMPAT_PATH: raw_compat, RELEASE_BASIS: raw_base, NOTES_PATH: raw_notes}
    require(len(files) <= MAX_FILES and sum(map(len, files.values())) <= MAX_ARCHIVE, "release file budget exceeded")
    output.mkdir(mode=0o700)
    pending = output / "payload.tar"
    with tarfile.open(pending, "x", format=tarfile.USTAR_FORMAT) as archive:
        for name, raw in sorted(files.items()):
            validate_path(name)
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(raw), 0o644
            archive.addfile(entry, BytesIO(raw))
    size = integer(pending.stat().st_size, limit=MAX_ARCHIVE)
    with pending.open("rb") as stream:
        asset = hashlib.file_digest(stream, "sha256").hexdigest()
    pending.rename(output / f"{asset}.tar")
    manifest = canonical_json({
        "v": 1, "channel": "stable", "version": version, "build_id": commit, "sequence": sequence,
        "published_at": spec["published_at"], "expires_at": spec["expires_at"], "os": "linux", "arch": "amd64",
        "schema": release.schema, "worker_protocol": release.worker_protocol, "updater_protocol": 1,
        "archive_size": size, "archive_sha256": asset, "files": file_table(files),
    })
    require(len(manifest) <= MAX_MANIFEST, "manifest is too large")
    subject = canonical_json({
        "v": 1, "purpose": SUBJECT_PURPOSE, "repository": REPOSITORY, "repository_id": REPOSITORY_ID,
        "commit": commit, "tree": spec["tree"], "tag": "v" + version, "version": version, "sequence": sequence,
        "manifest_sha256": sha(manifest), "archive_sha256": asset, "archive_size": size,
        "build_evidence_sha256": sha(evidence), "frontend_sha256": record["frontend_sha256"],
        "build_run": record["build_run"], "run_attempt": record["run_attempt"],
    })
    for name, raw in (("manifest.json", manifest), ("release-subject.json", subject), ("build-evidence.json", evidence),
                      ("compatibility.json", raw_compat), ("foundation.json", raw_base), ("notes.json", raw_notes)):
        put(output / name, raw)
    return subject


@dataclass(frozen=True)
class Trust:
    release: bytes
    approval: bytes


def trusted_keys(path, expected):
    raw = read_file(path, APPROVAL_LIMIT)
    require(sha(raw) == digest(expected), "trust record is not the independently pinned record")
    pinned = obj(raw, "v repository repository_id release_public_key approval_public_key")
    v1(pinned)
    require((pinned["repository"], pinned["repository_id"]) == (REPOSITORY, REPOSITORY_ID), "wrong trusted repository")
    trust = Trust(bytes.fromhex(digest(pinned["release_public_key"])),
                  bytes.fromhex(digest(pinned["approval_public_key"])))
    require(trust.release != trust.approval, "release signing and publication approval must use separate trust anchors")
    return trust


def detached(raw, signature, key):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    require(len(signature) == 64 and len(key) == 32, "invalid approval signature or key length")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, raw)
    except InvalidSignature as error:
        raise UpdateError("release approval signature invalid") from error


def _install_inputs(bundle, repo, wheelhouse, lock_pin, *, test_only=False):
    """Rebuild approved inputs locally, without executing anything in the checkout."""
    evidence = read_file(bundle / "build-evidence.json", APPROVAL_LIMIT)
    record = build_receipt(evidence)
    require(record["purpose"] == (TEST_BUILD_PURPOSE if test_only else BUILD_PURPOSE),
            "not an approved build environment")
    update_raw = read_file(bundle / "manifest.json", MAX_MANIFEST)
    update = obj(update_raw, " ".join(KEYS))
    subject = obj(read_file(bundle / "release-subject.json", APPROVAL_LIMIT))
    require((record["commit"], record["tree"], record["version"], record["tag"],
             sha(evidence), sha(update_raw), integer(update["sequence"]))
            == (subject["commit"], subject["tree"], subject["version"], subject["tag"],
                subject["build_evidence_sha256"], subject["manifest_sha256"], subject["sequence"])
            and (update["version"], update["build_id"]) == (record["version"], record["commit"]),
            "first-install and update builds differ")
    verify_reproduction(repo, record, update["files"])
    product, web = source_files(repo, record["commit"]), web_files(repo)
    allowed = {name: hashed for name, hashed in update["files"].items()
               if name not in {pair[0] for pair in EXTRA.values()}}
    require(file_table(product | web) == allowed, "first-install and Web payloads differ")
    bootstrap, files = first.project(git, read_file, repo, record["commit"], product, web, wheelhouse, lock_pin)
    return record, update, subject, bootstrap, files


def prepare_install(bundle, repo, wheelhouse, lock_pin, *, reuse=None, test_only=False):
    """Produce signing bytes only. Never accept a key or sign in the build job."""
    record, update, _, bootstrap, files = _install_inputs(bundle, repo, wheelhouse, lock_pin, test_only=test_only)
    dates = {}
    if reuse is not None:
        previous = read_file(reuse, first.MIB)
        prior = obj(previous)
        dates = {"issued": prior["published_at"], "expires": prior["expires_at"]}
    raw = first.manifest(record, update, bootstrap, files, **dates)
    require(reuse is None or previous == raw, "renewal would change the immutable installation")
    saved = bundle / "installation-wheels"
    saved.mkdir(mode=0o700)
    for name, body in files.items():
        if name.startswith("wheelhouse/") and name.endswith(".whl"):
            put(saved / name.split("/")[1], body)
    put(bundle / "installation-manifest.json", raw)
    return sha(raw)


def install_subject(bundle, repo, trust, lock_pin, now, *, signature=None, test_only=False, observe_only=False):
    """Bind two signed objects to one approval; reproduce the archive on each check."""
    record, update, subject, bootstrap, files = _install_inputs(
        bundle, repo, bundle / "installation-wheels", lock_pin, test_only=test_only)
    raw = read_file(bundle / "installation-manifest.json", first.MIB)
    install = obj(raw)
    signing_input = first.manifest(record, update, bootstrap, files, issued=install["published_at"],
                                   expires=install["expires_at"])
    require(raw == signing_input, "first-install manifest does not reproduce the reviewed build")
    creating = signature is not None
    if not creating:
        signature = read_file(bundle / "installation-manifest.sig", 64)
    detached(raw, signature, trust.release)
    prior = stamp(install["published_at"]) < stamp(update["published_at"])
    require(stamp(install["published_at"]) <= now and (observe_only or prior or now < stamp(install["expires_at"])),
            "installation manifest is outside the accepted interval")
    require(prior or install["expires_at"] == update["expires_at"], "inconsistent installation validity")
    name = first.filename(record["version"])
    path = bundle / name
    with (path.open("xb") if creating else TemporaryFile()) as stream:
        first.archive(stream, raw, signature, files)
        size = stream.tell()
        if not creating:
            stream.seek(0)
            expected = hashlib.file_digest(stream, "sha256").hexdigest()
    with open(path, "rb", opener=_regular_open) as archive:
        checksum = _copy_exact(archive, _Discard(), size)
    require(creating or checksum == expected, "first-install archive does not match the approved build")
    subject["installation"] = {"name": name, "sha256": checksum, "size": size, "manifest_sha256": sha(raw),
                               "runtime_lock_sha256": lock_pin, "renewal": prior}
    combined = canonical_json(subject)
    if creating:
        put(bundle / "installation-manifest.sig", signature)
        put(bundle / "distribution-subject.json", combined)
    else:
        require(combined == read_file(bundle / "distribution-subject.json", APPROVAL_LIMIT),
                "first-install asset is not bound to the approved release")
    return combined


def review_template(subject, acceptance_sha, clearance_sha, observed_receipt, expected_head, empty, now,
                    *, test_only=False):
    require(now.tzinfo is not None, "trusted clock required")
    record = build_receipt(observed_receipt)
    observed = sha(observed_receipt)
    expected = obj(subject)
    require((expected.get("build_evidence_sha256"), expected.get("build_run"), expected.get("run_attempt"))
            == (observed, record["build_run"], record["run_attempt"]), "independently observed tag attempt differs")
    return canonical_json({
        "v": 1, "purpose": TEST_APPROVAL_PURPOSE if test_only else APPROVAL_PURPOSE,
        "repository": REPOSITORY, "repository_id": REPOSITORY_ID, "subject_sha256": sha(subject),
        "verified_build_evidence_sha256": observed, "observed_run": record["build_run"],
        "observed_attempt": record["run_attempt"], "observed_tag_ref": record["git_ref"],
        "independent_acceptance_sha256": digest(acceptance_sha), "distribution_clearance_sha256": digest(clearance_sha),
        "expected_head": oid(expected_head), "allow_empty_channel": empty,
        "approved_at": instant(now), "expires_at": instant(now + timedelta(hours=24)),
    })


def validate_review(raw, signature, trust, subject, record, now, *, test_only=False, observe_only=False):
    detached(raw, signature, trust.approval)
    review = obj(raw, "v purpose repository repository_id subject_sha256 independent_acceptance_sha256 "
                      "distribution_clearance_sha256 verified_build_evidence_sha256 expected_head allow_empty_channel "
                      "approved_at expires_at observed_run observed_attempt observed_tag_ref")
    v1(review)
    purpose = TEST_APPROVAL_PURPOSE if test_only else APPROVAL_PURPOSE
    require((review["purpose"], review["repository"], review["repository_id"], review["subject_sha256"])
            == (purpose, REPOSITORY, REPOSITORY_ID, sha(subject)), "approval is for a different release or environment")
    approved, expires = stamp(review["approved_at"]), stamp(review["expires_at"])
    require(now.tzinfo is not None and approved <= now and approved < expires <= approved + timedelta(hours=24)
            and (observe_only or now < expires), "publication approval is not current")
    oid(review["expected_head"])
    require(type(review["allow_empty_channel"]) is bool, "invalid channel initialization approval")
    digest(review["independent_acceptance_sha256"])
    digest(review["distribution_clearance_sha256"])
    require((digest(review["verified_build_evidence_sha256"]), integer(review["observed_run"]),
             integer(review["observed_attempt"]), review["observed_tag_ref"])
            == (obj(subject).get("build_evidence_sha256"), record["build_run"], record["run_attempt"], record["git_ref"]),
            "signed approval does not verify the exact build evidence and tag attempt")
    return review


def _codec():
    from pivot_release_update.github_source import GitHubSource, decode_feed, encode_feed
    return GitHubSource, decode_feed, encode_feed


@dataclass(frozen=True)
class Prepared:
    manifest: Manifest
    raw: bytes
    subject: dict
    archive: Path
    metadata: tuple[bytes, bytes, bytes]
    review: dict


def prepared(bundle, approval, approval_sig, manifest_sig, trust, now, *, review_repo, test_only=False,
             observe_only=False):
    subject_raw = read_file(bundle / "release-subject.json", APPROVAL_LIMIT)
    subject = obj(subject_raw, "v purpose repository repository_id commit tree tag version sequence manifest_sha256 "
                              "archive_sha256 archive_size build_evidence_sha256 frontend_sha256 build_run run_attempt")
    v1(subject)
    evidence = read_file(bundle / "build-evidence.json", APPROVAL_LIMIT)
    record = build_receipt(evidence)
    # Only legacy synthetic fixtures can omit the separately signed installer.
    require(record["purpose"] == (TEST_BUILD_PURPOSE if test_only else BUILD_PURPOSE),
            "approval is for a different release or environment")
    full = not test_only or (bundle / "distribution-subject.json").exists()
    proof = read_file(bundle / "distribution-subject.json", APPROVAL_LIMIT) if full else subject_raw
    review = validate_review(approval, approval_sig, trust, proof, record, now,
                             test_only=test_only, observe_only=observe_only)
    raw = read_file(bundle / "manifest.json", MAX_MANIFEST)
    at = stamp(obj(raw)["published_at"]) if observe_only else now
    require(at <= now, "release was signed in the future")
    manifest = authenticate(raw, manifest_sig, trust.release, now=at)
    target = manifest.release
    require((record["purpose"], record["commit"], record["version"])
            == (TEST_BUILD_PURPOSE if test_only else BUILD_PURPOSE, target.build_id, target.version),
            "wrong build evidence environment or release identity")
    expected = {
        "v": 1, "purpose": SUBJECT_PURPOSE, "repository": REPOSITORY, "repository_id": REPOSITORY_ID,
        "commit": target.build_id, "tree": record["tree"], "tag": record["tag"], "version": target.version,
        "sequence": target.sequence, "manifest_sha256": manifest.fingerprint, "archive_sha256": manifest.archive_sha256,
        "archive_size": manifest.archive_size, "build_evidence_sha256": sha(evidence),
        "frontend_sha256": record["frontend_sha256"], "build_run": record["build_run"],
        "run_attempt": record["run_attempt"],
    }
    require(subject_raw == canonical_json(expected) and (manifest.os, manifest.arch, manifest.updater_protocol)
            == ("linux", "amd64", 1), "approved release subject does not match the authenticated files")
    if full:
        pin = digest(obj(proof)["installation"]["runtime_lock_sha256"])
        require(install_subject(bundle, review_repo, trust, pin, now, test_only=test_only,
                                observe_only=observe_only) == proof, "installation approval changed")
        subject = obj(proof)
    declared = dict(manifest.files)
    verify_reproduction(review_repo, record, declared)
    require(not any(path.startswith("plugins/") or path.endswith(".map") for path in declared)
            and {f"{root}/__init__.py" for root in SLOT_ROOTS} <= declared.keys()
            and all(path in declared for path, _ in EXTRA.values()), "not a managed Pivot Web payload")
    metadata = tuple(read_file(bundle / name, limit) for name, (_, limit) in EXTRA.items())
    check_metadata(manifest, metadata)
    archive = bundle / f"{manifest.archive_sha256}.tar"
    with TemporaryDirectory(prefix="pivot-release-validate-") as name, open(archive, "rb", opener=_regular_open) as stream:
        temp = Path(name)
        stage_archive(stream, manifest, temp / "asset.tar", temp / "payload")
        check_web_slot(temp / "payload", target.build_id, declared)
    return Prepared(manifest, raw, subject, archive, metadata, review)


def check_metadata(manifest, metadata):
    declared = dict(manifest.files)
    for (_, (name, _)), data in zip(EXTRA.items(), metadata, strict=True):
        require(sha(data) == declared.get(name), "release metadata digest mismatch")
    raw_compat, raw_base, raw_notes = metadata
    read_compatibility(raw_compat, declared[COMPAT_PATH], manifest.release.build_id)
    base = obj(raw_base, "v base_sha256")
    v1(base)
    digest(base["base_sha256"])
    read_notes(raw_notes, declared[NOTES_PATH], manifest.release)


def seal(bundle, approval, approval_sig, manifest_sig, trust, now, output, *, review_repo, test_only=False):
    candidate = prepared(bundle, approval, approval_sig, manifest_sig, trust, now,
                         review_repo=review_repo, test_only=test_only)
    _, _, encode_feed = _codec()
    feed = encode_feed(candidate.raw, manifest_sig, *candidate.metadata)
    output.mkdir(mode=0o700)
    for name, raw in (("feed.json", feed), ("approval.json", approval), ("approval.sig", approval_sig),
                      ("manifest.sig", manifest_sig)):
        put(output / name, raw)
    return candidate


def sealed(bundle, proofs, trust, now, *, review_repo, test_only=False, observe_only=False):
    signature = read_file(proofs / "manifest.sig", 64)
    candidate = prepared(bundle, read_file(proofs / "approval.json", APPROVAL_LIMIT),
                         read_file(proofs / "approval.sig", 64), signature, trust, now,
                         review_repo=review_repo, test_only=test_only, observe_only=observe_only)
    feed = read_file(proofs / "feed.json", FEED_LIMIT)
    _, _, encode_feed = _codec()
    require(feed == encode_feed(candidate.raw, signature, *candidate.metadata), "sealed feed bytes changed")
    return candidate, feed


class GitHubReads:
    """Fixed public reads. No credentials, URLs supplied by REST, redirects or mutations."""

    def __init__(self):
        # Do not use create_default_context: it can enable ambient SSLKEYLOGFILE.
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        paths = ssl.get_default_verify_paths()
        cafile = paths.openssl_cafile if Path(paths.openssl_cafile).is_file() else None
        capath = paths.openssl_capath if Path(paths.openssl_capath).is_dir() else None
        require(cafile or capath, "approved system CA store unavailable")
        self._tls.load_verify_locations(cafile=cafile, capath=capath)

    def _get(self, url, limit, *, json_api=False):
        headers = {"Accept-Encoding": "identity", "Cache-Control": "no-cache", "User-Agent": "Pivot-Stable-Publisher/1"}
        if json_api:
            headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10"})
        route = urlsplit(url)
        host = "api.github.com" if json_api else "raw.githubusercontent.com"
        require(route.scheme == "https" and route.netloc == host and not route.query and not route.fragment,
                "publisher read must use its fixed GitHub origin")
        conn = HTTPSConnection(host, timeout=12, context=self._tls)
        try:
            conn.request("GET", route.path, headers=headers)
            with conn.getresponse() as response:
                require(response.status == 200, f"GitHub returned HTTP {response.status}; no stable promotion")
                require(response.getheader("Content-Encoding", "identity") == "identity",
                        "unexpected GitHub content encoding while proving release")
                body = response.read(limit + 1)
        except (OSError, HTTPException, ValueError):
            raise UpdateError("GitHub read unavailable; no stable promotion") from None
        finally:
            conn.close()
        require(0 < len(body) <= limit, "GitHub response length exceeds its proof budget")
        return body

    def api(self, path=""):
        raw = self._get(f"{API}/repos/{REPOSITORY}{path}", META_LIMIT, json_api=True)
        try:
            doc = json.loads(raw, object_pairs_hook=strict_object)
        except (ValueError, UnicodeError, RecursionError) as error:
            raise UpdateError("invalid GitHub metadata") from error
        require(isinstance(doc, dict), "unexpected GitHub metadata")
        return doc

    def channel_head(self):
        doc = self.api(f"/git/ref/heads/{CHANNEL}")
        require(doc.get("ref") == f"refs/heads/{CHANNEL}" and _object_field(doc, "object").get("type") == "commit",
                "release channel ref is not established")
        return oid(_object_field(doc, "object").get("sha"))

    def feed_at(self, ref):
        if ref != f"refs/heads/{CHANNEL}":
            oid(ref)
        return self._get(f"{RAW}/{REPOSITORY}/{ref}/{FEED_PATH}", FEED_LIMIT)

    def prior_at(self, parent):
        # A Raw 404 is not proof of an empty channel. Use the pinned parent's
        # complete Git trees to distinguish first publication from a CDN miss.
        commit = self.api("/git/commits/" + oid(parent))
        require(commit.get("sha") == parent, "could not identify the channel parent")
        stable = self._tree_entry(_object_field(commit, "tree").get("sha"), "stable")
        if stable is None:
            return None
        require(stable.get("type") == "tree" and stable.get("mode") == "040000", "stable path is not a Git tree")
        prior = self._tree_entry(stable["sha"], "feed.json")
        if prior is None:
            return None
        require(prior.get("type") == "blob" and prior.get("mode") == "100644", "stable feed is not a regular Git blob")
        raw = self.feed_at(parent)
        identity = hashlib.sha1(f"blob {len(raw)}\0".encode("ascii") + raw, usedforsecurity=False).hexdigest()
        require(identity == oid(prior["sha"]), "stable feed bytes do not match the recorded parent")
        return raw

    def _tree_entry(self, tree, name):
        tree = oid(tree)
        record = self.api("/git/trees/" + tree)
        entries = record.get("tree")
        require(record.get("sha") == tree and record.get("truncated") is False and isinstance(entries, list)
                and all(isinstance(entry, dict) for entry in entries), "could not prove the complete channel tree")
        matches = [entry for entry in entries if entry.get("path") == name]
        require(len(matches) <= 1, "channel tree entries are ambiguous")
        return matches[0] if matches else None


def _object_field(record, field):
    value = record.get(field)
    require(isinstance(value, dict), "GitHub metadata is missing an expected object")
    return value


def verify_release_remote(candidate, remote, source):
    subject, manifest = candidate.subject, candidate.manifest
    repo = remote.api()
    require((repo.get("full_name"), repo.get("id"), repo.get("private"), repo.get("archived"))
            == (REPOSITORY, REPOSITORY_ID, False, False), "repository identity or public status changed")
    tag = subject["tag"]
    run_id = integer(subject["build_run"])
    attempt = integer(subject["run_attempt"])
    run_route = f"/actions/runs/{run_id}"
    # REST head_branch/path do not always contain a qualified ref. Both
    # responses must be consistent, and prepared() already requires trusted
    # approval of the observed complete ref/ref-type from this very attempt.
    for path in (run_route, f"{run_route}/attempts/{attempt}"):
        run = remote.api(path)
        full_path = f"{WORKFLOW}@refs/tags/{tag}"
        short_path = run.get("path") in (WORKFLOW, f"{WORKFLOW}@{tag}")
        ref_matches = ((run.get("path") == full_path and run.get("head_branch") in (None, tag))
                       or (short_path and run.get("head_branch") == tag))
        require(run.get("id") == run_id and type(run.get("run_attempt")) is int and run["run_attempt"] == attempt
                and run.get("event") == "push" and run.get("status") == "completed"
                and run.get("conclusion") == "success" and run.get("head_sha") == subject["commit"] and ref_matches
                and _object_field(run, "repository").get("id") == REPOSITORY_ID
                and _object_field(run, "head_repository").get("id") == REPOSITORY_ID,
                "approved public tag workflow attempt could not be verified")
    ref = remote.api("/git/ref/tags/" + tag)
    require(ref.get("ref") == "refs/tags/" + tag, "GitHub returned a different tag")
    target = _object_field(ref, "object")
    install = subject.get("installation")
    if install:
        require(target.get("type") == "tag", "stable installation requires an annotated tag")
    if target.get("type") == "tag":
        annotated = remote.api("/git/tags/" + oid(target.get("sha")))
        if install:
            require(annotated.get("sha") == target["sha"], "annotated tag identity changed")
        require(annotated.get("tag") == tag, "annotated Git tag does not match the published version")
        target = _object_field(annotated, "object")
    require(target.get("type") == "commit" and oid(target.get("sha")) == subject["commit"],
            "published tag does not select the approved commit")
    commit = remote.api("/git/commits/" + subject["commit"])
    require(commit.get("sha") == subject["commit"] and _object_field(commit, "tree").get("sha") == subject["tree"],
            "published tag does not select the approved tree")
    release = remote.api("/releases/tags/" + tag)
    require(release.get("tag_name") == tag and release.get("draft") is False
            and release.get("prerelease") is False and release.get("immutable") is True,
            "release is not a published, stable, immutable GitHub Release")
    assets = release.get("assets")
    require(isinstance(assets, list) and all(isinstance(asset, dict) for asset in assets),
            "GitHub release assets cannot be verified")
    name = f"{manifest.archive_sha256}.tar"
    exact = [asset for asset in assets if asset.get("name") == name]
    require(len(exact) == 1 and exact[0].get("state") == "uploaded" and exact[0].get("size") == manifest.archive_size
            and exact[0].get("digest") in (None, "sha256:" + manifest.archive_sha256), "exact release asset missing or mismatched")
    if install:
        cold = [asset for asset in assets if asset.get("name") == install["name"]]
        require(len(assets) == 2 and len(cold) == 1 and cold[0].get("state") == "uploaded"
                and cold[0].get("size") == install["size"] and cold[0].get("digest") == "sha256:" + install["sha256"]
                and exact[0].get("digest") == "sha256:" + manifest.archive_sha256,
                "expected exactly two independently approved release assets")
        origin = f"https://github.com/{REPOSITORY}/releases"
        require(repo.get("visibility") == "public" and release.get("html_url") == f"{origin}/tag/{tag}"
                and all(asset.get("browser_download_url") == f"{origin}/download/{tag}/{asset['name']}"
                        for asset in assets), "release paths do not match the official installation channel")
        stamp(release.get("published_at"))
        first.verify_public(source, manifest.release.version, install, _copy_exact, _Discard())
    # Verify the same public byte stream that the installed updater will consume.
    # Do not use browser_download_url, target_commitish or the API digest as proof.
    with source.open_archive(manifest) as incoming:
        require(_copy_exact(incoming, _Discard(), manifest.archive_size) == manifest.archive_sha256,
                "public release asset bytes do not match the signature")


class _Discard:
    def write(self, _value):
        pass


def check_predecessor(raw, candidate, trust, now):
    reused = candidate.subject.get("installation", {}).get("renewal", False)
    if raw is None:
        require(not reused, "cannot first-publish an old installation")
        require(candidate.review["allow_empty_channel"], "first stable promotion was not independently approved")
        return
    require(not candidate.review["allow_empty_channel"], "channel is no longer empty; review the current release")
    _, decode_feed, _ = _codec()
    envelope = decode_feed(raw)
    previous_raw = envelope.raw_manifest
    # Verify an expired predecessor at its signed issuance instant only to
    # recover its historical identity, never to offer it as an update.
    previous_doc = obj(previous_raw, " ".join(sorted(KEYS)))
    previous_issued = stamp(previous_doc["published_at"])
    require(previous_issued <= now, "existing stable release was signed in the future")
    previous = authenticate(previous_raw, envelope.raw_signature, trust.release, now=previous_issued)
    check_metadata(previous, (envelope.raw_compat, envelope.raw_foundation, envelope.raw_notes))
    old, new = previous.release, candidate.manifest.release
    require((new.schema, new.worker_protocol, candidate.metadata[1])
            == (old.schema, old.worker_protocol, envelope.raw_foundation),
            "stable cannot change the database schema, Worker protocol or running foundation")
    next_doc = obj(candidate.raw, " ".join(sorted(KEYS)))
    require(stamp(next_doc["published_at"]) >= previous_issued, "candidate predates the existing stable decision")
    if new == old:
        keys = KEYS - {"published_at", "expires_at"}
        require(all(previous_doc[key] == next_doc[key] for key in keys)
                and stamp(next_doc["published_at"]) > previous_issued
                and stamp(next_doc["expires_at"]) > previous.expires_at, "renewal changed release content or did not advance validity")
    else:
        require(not reused, "new versions need their own installation snapshot")
        require(new.sequence > old.sequence and version_order(new.version) > version_order(old.version)
                and new.build_id != old.build_id, "stable release must advance version, build and sequence")


def plan_promotion(bundle, proofs, trust, now, *, review_repo, remote=None, source=None, test_only=False):
    require(not test_only or (remote is not None and source is not None), "synthetic promotion cannot contact GitHub")
    candidate, feed = sealed(bundle, proofs, trust, now, review_repo=review_repo, test_only=test_only)
    if source is None:
        GitHubSource, _, _ = _codec()
        source = GitHubSource(public_key=trust.release, now=lambda: datetime.now(timezone.utc))
    remote = remote if remote is not None else GitHubReads()
    expected = candidate.review["expected_head"]
    require(remote.channel_head() == expected, "release channel parent changed; obtain fresh approval")
    check_predecessor(remote.prior_at(expected), candidate, trust, now)
    verify_release_remote(candidate, remote, source)
    recheck = now if test_only else datetime.now(timezone.utc)
    authenticate(candidate.raw, read_file(proofs / "manifest.sig", 64), trust.release, now=recheck)
    require(recheck < stamp(candidate.review["expires_at"]) and remote.channel_head() == expected,
            "approval expired or channel changed during remote asset verification")
    return canonical_json({"query": MUTATION, "variables": {"input": {
        "branch": {"repositoryNameWithOwner": REPOSITORY, "refName": f"refs/heads/{CHANNEL}"},
        "expectedHeadOid": expected, "message": {"headline": "Promote Pivot " + candidate.manifest.release.version},
        "fileChanges": {"additions": [{"path": FEED_PATH, "contents": b64encode(feed).decode("ascii")}]},
    }}})


def verify_promoted(bundle, proofs, trust, head, now, *, review_repo, remote=None, test_only=False):
    require(not test_only or remote is not None, "synthetic promotion cannot contact GitHub")
    candidate, local_feed = sealed(bundle, proofs, trust, now, review_repo=review_repo,
                                   test_only=test_only, observe_only=True)
    remote = remote if remote is not None else GitHubReads()
    observed = remote.channel_head()
    if head is not None:
        require(observed == oid(head), "the requested stable commit is not the current channel head")
    commit = remote.api("/git/commits/" + observed)
    parents = commit.get("parents")
    require(commit.get("sha") == observed and isinstance(parents, list) and len(parents) == 1
            and isinstance(parents[0], dict) and parents[0].get("sha") == candidate.review["expected_head"], "promotion parent could not be confirmed")
    require(remote.feed_at(observed) == local_feed
            and remote.feed_at(f"refs/heads/{CHANNEL}") == local_feed
            and remote.channel_head() == observed, "promoted feed is not yet confirmed at its immutable and live URLs")
    return {"channel_head": observed, "feed_sha256": sha(local_feed),
            "approval_expired": now >= stamp(candidate.review["expires_at"]),
            "manifest_expired": now >= candidate.manifest.expires_at}


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="action")
    measure = sub.add_parser("measure-build", help="record the actual built frontend and pinned source identity")
    measure.add_argument("--repo", required=True, type=Path)
    measure.add_argument("--commit", required=True)
    measure.add_argument("--version", required=True)
    measure.add_argument("--run-id", required=True, type=int)
    measure.add_argument("--run-attempt", required=True, type=int)
    for name in ("git-ref", "ref-type", "event", "workflow-ref", "workflow-sha"):
        measure.add_argument("--" + name, required=True)
    measure.add_argument("--out", required=True, type=Path)
    pack = sub.add_parser("prepare", help="write unsigned deterministic archive, manifest and release subject")
    for name in ("repo", "spec", "build-evidence", "compatibility", "notes", "out"):
        pack.add_argument("--" + name, required=True, type=Path)
    cold = sub.add_parser("prepare-install", help="project the exact unsigned installation manifest")
    cold.add_argument("--repo", required=True, type=Path)
    cold.add_argument("--bundle", required=True, type=Path)
    cold.add_argument("--wheelhouse", required=True, type=Path)
    cold.add_argument("--runtime-lock-sha256", required=True)
    cold.add_argument("--reuse-install-manifest", type=Path)
    bind = sub.add_parser("bind-install", help="verify a detached installation signature and bind both assets")
    for name in ("bundle", "review-repo", "installation-signature"):
        bind.add_argument("--" + name, required=True, type=Path)
    review = sub.add_parser("approval-template", help="write exact bytes for the independent approver, not an approval")
    for name in ("bundle", "acceptance", "clearance", "observed-ci-evidence", "review-repo", "out"):
        review.add_argument("--" + name, required=True, type=Path)
    review.add_argument("--expected-channel-head", required=True)
    review.add_argument("--first-release", action="store_true")
    for command in (review, bind):
        command.add_argument("--trust", required=True, type=Path)
        command.add_argument("--trust-sha256", required=True)
        command.add_argument("--runtime-lock-sha256", required=True)
    authorize = sub.add_parser("seal", help="verify both detached signatures and write the one-file channel snapshot")
    plan = sub.add_parser("plan-promotion", help="verify the exact existing GitHub Release and produce a CAS request, not a push")
    for command in (authorize, plan):
        for name in ("bundle", "trust", "review-repo", "out"):
            command.add_argument("--" + name, required=True, type=Path)
        command.add_argument("--trust-sha256", required=True)
    for name in ("approval", "approval-signature", "manifest-signature"):
        authorize.add_argument("--" + name, required=True, type=Path)
    plan.add_argument("--proofs", required=True, type=Path)
    verify = sub.add_parser("verify-promoted", help="confirm the exact public feed by branch and immutable commit")
    for name in ("bundle", "proofs", "trust", "review-repo"):
        verify.add_argument("--" + name, required=True, type=Path)
    verify.add_argument("--trust-sha256", required=True)
    verify.add_argument("--head")
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    try:
        if args.action == "measure-build":
            invocation = {name: getattr(args, name) for name in RUN_FIELDS if name != "build_run"}
            invocation["build_run"] = args.run_id
            record, _ = web_identity(args.repo, args.commit, args.version, invocation)
            put(args.out, canonical_json(record))
        elif args.action == "prepare":
            subject = prepare(args.repo, args.spec, args.build_evidence, args.compatibility, args.notes, args.out)
            print(subject.decode("ascii"))
        elif args.action == "prepare-install":
            print(prepare_install(args.bundle, args.repo, args.wheelhouse, args.runtime_lock_sha256,
                                  reuse=args.reuse_install_manifest))
        elif args.action == "bind-install":
            subject = install_subject(args.bundle, args.review_repo, trusted_keys(args.trust, args.trust_sha256),
                                      args.runtime_lock_sha256, now,
                                      signature=read_file(args.installation_signature, 64))
            print(subject.decode("ascii"))
        elif args.action == "approval-template":
            subject = install_subject(args.bundle, args.review_repo, trusted_keys(args.trust, args.trust_sha256),
                                      args.runtime_lock_sha256, now)
            observed = read_file(args.observed_ci_evidence, APPROVAL_LIMIT)
            require(observed == read_file(args.bundle / "build-evidence.json", APPROVAL_LIMIT),
                    "approved publisher receipt differs from the independently observed tag attempt")
            record = build_receipt(observed)
            require(record["purpose"] == BUILD_PURPOSE, "synthetic build evidence cannot be publicly approved")
            manifest = obj(read_file(args.bundle / "manifest.json", MAX_MANIFEST), " ".join(KEYS))
            verify_reproduction(args.review_repo, record, manifest["files"])
            put(args.out, review_template(subject, sha(read_file(args.acceptance, 2 << 20)),
                                          sha(read_file(args.clearance, 2 << 20)), observed,
                                          args.expected_channel_head, args.first_release, now))
        elif args.action == "seal":
            trust = trusted_keys(args.trust, args.trust_sha256)
            seal(args.bundle, read_file(args.approval, APPROVAL_LIMIT), read_file(args.approval_signature, 64),
                 read_file(args.manifest_signature, 64), trust, now, args.out, review_repo=args.review_repo)
        elif args.action == "plan-promotion":
            trust = trusted_keys(args.trust, args.trust_sha256)
            put(args.out, plan_promotion(args.bundle, args.proofs, trust, now, review_repo=args.review_repo))
        elif args.action == "verify-promoted":
            trust = trusted_keys(args.trust, args.trust_sha256)
            result = verify_promoted(args.bundle, args.proofs, trust, args.head, now, review_repo=args.review_repo)
            print(canonical_json(result).decode("ascii"))
    except (OSError, TypeError, ValueError, KeyError, UpdateError, ImportError, HTTPException,
            subprocess.SubprocessError) as error:
        print(f"Pivot release blocked: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(cli())
