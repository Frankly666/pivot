"""Build, verify and promote one protected GitHub Actions batch."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha1, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from install import pivot as bootstrap
from pivot_release_update.artifact import MAX_COMPATIBILITY, stage_archive
from pivot_release_update.control import RELEASE_BASIS, SLOT_ROOTS
from pivot_release_update.discovery import COMPAT_PATH, read_compatibility
from pivot_release_update.managed import check_web_slot
from pivot_release_update.manifest import (
    KEYS, MAX_ARCHIVE, MAX_FILES, MAX_MANIFEST, Manifest, Release, UpdateError,
    canonical_json, digest, integer, stamp, token, validate_path, version_order,
)
from pivot_release_update.notes import MAX_NOTES, NOTES_PATH, read_notes
from scripts.pivot_release import (
    REPOSITORY, REPOSITORY_ID, WORKFLOW, file_table, git, git_id,
    instant, obj, oid, put, read_file, source_files, web_files, _regular_open,
)

MIB = 1 << 20
MAX_SNAPSHOT = 1040 * MIB
LOCK = "packaging/release/python-runtime-linux-amd64.lock"
CI_LOCK = "packaging/release/python-linux-amd64.lock"
MAGPIE_URL = "https://usemagpie.ai/files/v0.1.5565/magpie-cli-linux-amd64"
MAGPIE_SHA = "a934c87fe4b876a6736f68bf1ef047a81391693b81e6965f1c9fae09c4bf504c"
# Independent publish allowlist. Do not import or run the Git tree being approved.
BASE_ROOTS = ("pivot_cloud", "pivot_worker", "pivot_release_update")
EXACT = frozenset("""
alembic.ini pyproject.toml agent/SYSTEM.md agent/rules/routing.md agent/rules/safety.md
deploy/preview.py deploy/preview_web.py deploy/cloud_service.py deploy/cloud_web.py
deploy/magpie-release.lock deploy/release_service.py deploy/prepare_github_update_profile.py
deploy/initialize_github_update.py
migrations/env.py migrations/script.py.mako migrations/versions/0001_initial_9_tables.py
migrations/versions/0002_jobs_available_at.py migrations/versions/0003_scopes.py migrations/versions/0004_perf_indexes.py migrations/versions/0005_claim_index.py
skills/pivot-super-agent/SKILL.md plugins/input-only.json plugins/portable-readonly.json
plugins/ide-review-sync/plugin.yaml plugins/ide-review-sync/run.sh
packaging/install/README.md packaging/install/AGENT-INSTALL.md packaging/install/knot-devcloud-domain.json
""".split()) | frozenset(path for name in ("research", "code-change", "external-publish")
                       for path in (f"plugins/{name}/plugin.yaml", f"plugins/{name}/skills/{name}/SKILL.md"))
REQUIRED = EXACT | {root + "/__init__.py" for root in BASE_ROOTS} | {
    "pivot_cloud/auth.py", "pivot_cloud/gateway.py", "pivot_cloud/peer.py", "pivot_cloud/routes.py",
    "pivot_worker/host.py", "pivot_app/cloud_business.py", "pivot_app/main.py",
    "frontend/dist/index.html"}
BUILTINS = {"pivot_app/skills/capability-install/SKILL.md", "pivot_app/skills/plugin-author/SKILL.md"}


def require(ok, message):
    if not ok:
        raise UpdateError(message)


def sha(raw):
    return sha256(raw).hexdigest()


def filename(version):
    version_order(version)
    return f"pivot-{version}-linux-amd64-source.tar"


def tracked(git, repo, commit):
    """Only projected, regular Git blobs; runtime config and local checkout state never enter."""
    paths = sorted(EXACT | set(BASE_ROOTS) | {"install/pivot.py", LOCK, CI_LOCK})
    rows = git(repo, "ls-tree", "-r", "-z", commit, "--", *paths).split(b"\0")[:-1]
    require(len(rows) <= 6000, "too many first-install files")
    files, total = {}, 0
    for row in rows:
        header, name = row.decode("ascii").split("\t", 1)
        mode, kind, blob = header.split()
        require(mode in {"100644", "100755"} and kind == "blob" and name not in files
                and (name in paths or (name.split("/")[0] in BASE_ROOTS and name.endswith(".py"))),
                "unreviewed first-install Git path or mode")
        size = int(git(repo, "cat-file", "-s", blob))
        total += size
        require(0 <= size <= 512 * MIB and total <= 1024 * MIB, "first-install Git projection too large")
        files[name] = git(repo, "cat-file", "blob", blob)
    return files


def wheels(directory, read, lock, ci_lock, pin):
    require(sha(lock) == digest(pin) and 0 < len(lock) <= MIB and lock.endswith(b"\n") and b"\r" not in lock,
            "runtime lock is not the approved Linux lock")
    expected, names = {}, set()
    ci = set(ci_lock.splitlines())
    require(set(lock.splitlines()) < ci, "runtime lock must be a strict subset of the CI lock")
    for line in lock.splitlines():
        match = re.fullmatch(rb"([a-z0-9][a-z0-9.-]*)==([A-Za-z0-9.!+_-]+) --hash=sha256:([0-9a-f]{64})", line)
        require(match, "invalid runtime lock entry")
        normalized = re.sub(r"[-_.]+", "-", match[1].decode("ascii"))
        require(normalized not in names and match[3] not in expected, "duplicate runtime lock entry")
        names.add(normalized)
        expected[match[3]] = (normalized, match[2].decode("ascii"))
    require(0 < len(expected) <= 1000 and directory.absolute() == directory.resolve(strict=True)
            and directory.is_dir(), "invalid Linux wheel directory")
    result, total = {}, 0
    for entry in directory.iterdir():
        info = entry.lstat()
        total += info.st_size
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and total <= 1024 * MIB
                and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.whl", entry.name),
                "wheelhouse must contain only independent, regular wheels")
        data = read(entry, 512 * MIB)
        value = sha(data).encode("ascii")
        parts = entry.name[:-4].split("-")
        require(len(parts) in (5, 6) and expected.pop(value, None) ==
                (re.sub(r"[-_.]+", "-", parts[0]).lower(), parts[1]), "unapproved or mislabeled Linux wheel")
        result["wheelhouse/" + entry.name] = data
    require(not expected, "missing approved Linux wheels")
    return result | {"wheelhouse/requirements.txt": lock}


def project(git, read, repo, commit, product, web, wheelhouse, pin):
    files = tracked(git, repo, commit)
    require({"install/pivot.py", LOCK, CI_LOCK} <= files.keys(), "cold installer or dependency locks missing")
    bootstrap = files.pop("install/pivot.py")
    require(0 < len(bootstrap) <= MIB, "invalid cold-install bootstrap size")
    wheel_files = wheels(wheelhouse, read, files.pop(LOCK), files.pop(CI_LOCK), pin)
    require(all(name.endswith(".py") or name in BUILTINS for name in product),
            "unapproved first-install product path")
    files.update(product | web | wheel_files)
    require(REQUIRED | BUILTINS <= files.keys() and len(files) <= 6000 and sum(map(len, files.values())) <= 1024 * MIB,
            "incomplete or oversized first-install projection")
    for name, raw in files.items():
        require(all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,254}", p) for p in name.split("/"))
                and len(raw) <= 512 * MIB and "__pycache__" not in name.split("/"),
                "unsafe first-install path")
        # Verify USTAR representability before writing the archives.
        tarfile.TarInfo("files/" + name).tobuf(tarfile.USTAR_FORMAT)
    asset = json.loads(files["deploy/magpie-release.lock"])["assets"]["linux-x86_64"]
    require((asset["url"], asset["sha256"]) == (MAGPIE_URL, MAGPIE_SHA), "unapproved Magpie runtime")
    return bootstrap, files


INDEX = "pivot-release.json"
BUNDLE = "pivot-release.jsonl"
NATIVE = "github-immutable-v1"
PREDICATE = "https://slsa.dev/provenance/v1"
FOREVER = "9999-12-31T23:59:59Z"
INDEX_LIMIT = 512 * 1024
BUNDLE_LIMIT = 1024 * 1024
INDEX_KEYS = "v source repository repository_id tag commit tree version sequence source_name source_sha256 source_size manifest compat foundation notes"
COLD = "github-foundation-only-v1"
FOUNDATION_ONLY = "foundation-only"
UPDATE_BASELINE = "update-baseline"
DECLARATION = "packaging/release/foundation-only"
UPDATE_DECLARATION = "packaging/release/update-baseline"
COLD_KEYS = ("v source repository repository_id tag commit tree version sequence source_name source_sha256 "
             "source_size foundation schema worker_protocol previous_index_sha256 published_at run_id run_attempt")
SCHEMA = "0005"
WORKER_PROTOCOL = 1
PIN = "packaging/release/native-previous.json"


def foundation(files):
    immutable = {name: value for name, value in files.items()
                 if name.split("/", 1)[0] not in SLOT_ROOTS
                 and not name.startswith(("frontend/dist/", "packaging/install/"))}
    return {"v": 1, "base_sha256": sha(canonical_json(immutable))}


def write_tar(path, members, cap):
    with tarfile.open(path, "x", format=tarfile.USTAR_FORMAT) as out:
        for name, data in members:
            entry = tarfile.TarInfo(name)
            entry.mode, entry.size = 0o644, len(data)
            out.addfile(entry, BytesIO(data))
    return measure(path, cap)


def measure(path, cap):
    with open(path, "rb", opener=_regular_open) as stream:
        size = integer(os.fstat(stream.fileno()).st_size, limit=cap)
        return size, file_digest(stream, "sha256").hexdigest()


def cold_manifest(version, commit, tree, sequence, issued, bootstrap, files):
    return canonical_json({
        "v": 1, "purpose": "pivot-intranet-source-v1", "channel": "stable", "mode": "intranet-http",
        "version": version, "build_id": commit, "build_tree": tree, "os": "linux", "arch": "x86_64",
        "sequence": sequence, "published_at": issued, "expires_at": FOREVER,
        "bootstrap_sha256": sha(bootstrap), "bootstrap_size": len(bootstrap),
        "magpie_url": MAGPIE_URL, "magpie_sha256": MAGPIE_SHA, "magpie_size": 98754722,
        "files": file_table(files), "file_sizes": {name: len(raw) for name, raw in files.items()},
    })


def known_compatibility(commit):
    return {
        "v": 1, "build_id": commit, "apis": ["pivot.plugin/v1"],
        "runners": ["claude-code", "shell-script"],
        "renderers": ["code_diff", "ide_link", "publish_receipt", "report"],
        "builtins": ["code-change", "external-publish", "ide-review-sync", "research"],
    }


def normal_notes(version, commit):
    return {"v": 1, "build_id": commit, "version": version, "locale": "zh-CN",
            "features": [], "improvements": [], "fixes": []}


def index(raw, version, now):
    require(0 < len(raw) <= INDEX_LIMIT, "release index too large")
    doc = obj(raw, INDEX_KEYS)
    require(type(doc["v"]) is int and doc["v"] == 1 and
            (doc["source"], doc["repository"], doc["repository_id"]) == (NATIVE, REPOSITORY, REPOSITORY_ID)
            and type(doc["repository_id"]) is int, "wrong native index protocol or repository")
    require(doc["version"] == version and doc["tag"] == "v" + version
            and doc["source_name"] == filename(version), "wrong native index tag or asset")
    oid(doc["commit"])
    oid(doc["tree"])
    digest(doc["source_sha256"])
    integer(doc["source_size"], limit=MAX_SNAPSHOT)
    sequence = integer(doc["sequence"])
    data = doc["manifest"]
    require(isinstance(data, dict) and data.keys() == KEYS and len(canonical_json(data)) <= MAX_MANIFEST
            and type(data["v"]) is int and data["v"] == 1, "bad Web update manifest")
    require((data["channel"], data["os"], data["arch"], data["version"], data["build_id"],
             integer(data["sequence"]), integer(data["updater_protocol"]))
            == ("stable", "linux", "amd64", version, doc["commit"], sequence, 1), "native update identity mismatch")
    require(data["expires_at"] == FOREVER and stamp(data["published_at"]) <= now < stamp(FOREVER),
            "native release has conflicting or future dates")
    files = data["files"]
    require(isinstance(files, dict) and len(files) <= MAX_FILES and
            {f"{root}/__init__.py" for root in SLOT_ROOTS} |
            {"pivot_app/main.py", "frontend/dist/index.html", COMPAT_PATH, RELEASE_BASIS, NOTES_PATH} <= files.keys()
            and any(p.startswith("frontend/dist/assets/") and p.endswith(".js") for p in files),
            "incomplete update file table")
    for p, value in files.items():
        validate_path(p)
        require(not p.startswith("plugins/"), "in-place plugin replacement refused")
        digest(value)
    release = Release(version, doc["commit"], sequence, token(data["schema"]), integer(data["worker_protocol"]))
    compat = canonical_json(doc["compat"])
    read_compatibility(compat, files[COMPAT_PATH], doc["commit"])
    notes = canonical_json(doc["notes"])
    read_notes(notes, files[NOTES_PATH], release)
    base = canonical_json(doc["foundation"])
    require(len(base) <= MAX_COMPATIBILITY and sha(base) == files[RELEASE_BASIS], "wrong update foundation bytes")
    parsed_base = obj(base, "v base_sha256")
    require(type(parsed_base["v"]) is int and parsed_base["v"] == 1, "unknown foundation format")
    digest(parsed_base["base_sha256"])
    return doc, Manifest(release, "linux", "amd64", 1, integer(data["archive_size"], limit=MAX_ARCHIVE),
                         digest(data["archive_sha256"]), tuple(files.items()), sha(canonical_json(data)), stamp(FOREVER))


def committed_declaration(repo, commit, path, expected, label):
    rows = git(repo, "ls-tree", "-z", commit, "--", path)
    if not rows:
        return False
    require(re.fullmatch(rb"100644 blob [0-9a-f]{40}\t" + re.escape(path.encode()) + rb"\x00", rows)
            and git(repo, "cat-file", "-s", f"{commit}:{path}").strip() == str(len(expected)).encode()
            and git(repo, "cat-file", "blob", f"{commit}:{path}") == expected,
            f"invalid committed {label} declaration")
    return True


def declaration_kind(repo, commit):
    cold = committed_declaration(
        repo, commit, DECLARATION, b"foundation-only\n", FOUNDATION_ONLY)
    baseline = committed_declaration(
        repo, commit, UPDATE_DECLARATION, b"update-baseline\n", UPDATE_BASELINE)
    require(not (cold and baseline),
            "foundation-only and update-baseline declarations are mutually exclusive")
    if cold:
        return FOUNDATION_ONLY
    return UPDATE_BASELINE if baseline else "normal"


def cold_declared(repo, commit):
    return declaration_kind(repo, commit) == FOUNDATION_ONLY


def require_artifact_declaration(repo, doc, manifest):
    declared = declaration_kind(repo, doc["commit"])
    require((declared == FOUNDATION_ONLY) == (manifest is None),
            "candidate kind differs from committed declaration")


def preflight_kind(repo, commit, previous_path):
    """Detect known foundation changes and declarations before a tag."""
    before = read_file(previous_path, INDEX_LIMIT)
    prev, manifest = index(before, obj(before, INDEX_KEYS)["version"], datetime.now(timezone.utc))
    paths = sorted(set(BASE_ROOTS) | {name for name in EXACT if not name.startswith("packaging/install/")} | {LOCK})
    def projection(ref):
        result = {}
        for row in git(repo, "ls-tree", "-r", "-z", oid(ref), "--", *paths).split(b"\0")[:-1]:
            header, name = row.decode("ascii").split("\t", 1)
            if name in paths or name.endswith(".py"):
                mode, kind, blob = header.split()
                require(mode in {"100644", "100755"} and kind == "blob", "unsupported foundation path")
                result[name] = blob
        return result

    changed = (projection(prev["commit"]) != projection(commit)
               or (manifest.release.schema, manifest.release.worker_protocol) != (SCHEMA, WORKER_PROTOCOL))
    declared = declaration_kind(repo, commit)
    require((declared != "normal") == changed,
            "foundation change requires exactly one committed declaration; unchanged foundation requires normal")
    return declared


def candidate_index(raw, version, now):
    require(0 < len(raw) <= INDEX_LIMIT, "candidate index too large")
    if obj(raw).get("source") != COLD:
        return index(raw, version, now)
    doc = obj(raw, COLD_KEYS)
    require(raw == canonical_json(doc) and type(doc["v"]) is int and doc["v"] == 1
            and doc["repository"] == REPOSITORY and type(doc["repository_id"]) is int
            and doc["repository_id"] == REPOSITORY_ID and doc["version"] == version
            and doc["tag"] == "v" + version and doc["source_name"] == filename(version)
            and integer(doc["sequence"]) > 1 and stamp(doc["published_at"]) <= now
            and doc["schema"] == SCHEMA and integer(doc["worker_protocol"]) == WORKER_PROTOCOL,
            "invalid foundation-only identity, sequence or runtime protocol")
    for key in ("commit", "tree"):
        oid(doc[key])
    for key in ("source_sha256", "previous_index_sha256"):
        digest(doc[key])
    integer(doc["source_size"], limit=MAX_SNAPSHOT)
    integer(doc["run_id"])
    integer(doc["run_attempt"])
    base = obj(canonical_json(doc["foundation"]), "v base_sha256")
    require(type(base["v"]) is int and base["v"] == 1, "unknown foundation format")
    digest(base["base_sha256"])
    return doc, None


def predecessor_bytes(before, doc, now, *, allow_foundation_change=False):
    if before is None:
        require(doc["source"] == NATIVE and doc["sequence"] == 1, "later releases require the verified previous index")
        return
    prev, old = index(before, obj(before, INDEX_KEYS)["version"], now)
    cold = doc["source"] == COLD
    current = doc if cold else doc["manifest"]
    require(doc["sequence"] == prev["sequence"] + 1 and doc["commit"] != prev["commit"]
            and version_order(doc["version"]) > version_order(prev["version"])
            and stamp(current["published_at"]) >= stamp(prev["manifest"]["published_at"]),
            "must advance immutable version, commit, sequence and timestamp")
    if cold:
        require(doc["previous_index_sha256"] == sha(before), "wrong previous index digest")
        require((doc["foundation"], current["schema"], current["worker_protocol"]) !=
                (prev["foundation"], old.release.schema, old.release.worker_protocol),
                "unchanged foundation needs a normal candidate")
        return
    unchanged = ((doc["foundation"], current["schema"], current["worker_protocol"]) ==
                 (prev["foundation"], old.release.schema, old.release.worker_protocol))
    if allow_foundation_change:
        require(not unchanged, "unchanged foundation needs a normal candidate")
    else:
        require(unchanged, "Web update cannot change running foundation, schema or Worker protocol")


def predecessor(path, doc, now, *, allow_foundation_change=False):
    predecessor_bytes(read_file(path, INDEX_LIMIT) if path is not None else None, doc, now,
                      allow_foundation_change=allow_foundation_change)


def build(repo, commit, version, dist, wheelhouse, output, sequence, prior, notes_path=None, *, run_id=None, run_attempt=None, verified_previous_sha256=None):
    version_order(version)
    integer(sequence)
    before = read_file(prior, INDEX_LIMIT) if prior is not None else None
    if before is not None:
        require(sha(before) == digest(verified_previous_sha256), "wrong verified previous index digest")
    else:
        require(verified_previous_sha256 is None, "previous digest without a previous index")
    tree = git_id(repo, commit)
    issued = instant(datetime.fromisoformat(git(repo, "show", "-s", "--format=%cI", commit).decode("ascii").strip()))
    now = datetime.now(timezone.utc)
    require(stamp(issued) <= now, "commit timestamp is in the future")
    require(dist.absolute() == repo.absolute() / "frontend/dist", "expected the protected build's frontend/dist")
    declared = declaration_kind(repo, commit)
    require(before is not None or declared == "normal",
            "foundation declarations require a verified previous index")
    web = web_files(repo)
    check_web_slot(repo.absolute(), commit, file_table(web))
    product = source_files(repo, commit)
    wheel_pin = sha(git(repo, "cat-file", "blob", f"{commit}:{LOCK}"))
    boot, cold = project(git, read_file, repo, commit, product, web, wheelhouse, wheel_pin)
    base = foundation(file_table(cold))
    cold_only = declared == FOUNDATION_ONLY
    update_baseline = declared == UPDATE_BASELINE
    if cold_only:
        require(prior is not None and notes_path is None, "foundation-only requires the verified previous index and no Web notes")
        integer(run_id)
        integer(run_attempt)
    else:
        compat = known_compatibility(commit)
        notes = obj(read_file(notes_path, MAX_NOTES)) if notes_path is not None else normal_notes(version, commit)
        slot = product | web | {COMPAT_PATH: canonical_json(compat), RELEASE_BASIS: canonical_json(base),
                                 NOTES_PATH: canonical_json(notes)}
        require(len(slot) <= MAX_FILES and sum(map(len, slot.values())) <= MAX_ARCHIVE, "Web payload too large")
    raw_source = cold_manifest(version, commit, tree, sequence, issued, boot, cold)
    require(len(raw_source) <= MIB, "first-install manifest too large")
    require(not output.exists() and not output.is_symlink(), "use a fresh output directory")
    require(output.parent.absolute().resolve(strict=True) == output.parent.absolute(), "unsafe output parent")
    # Build nonpublic candidates in a temporary neighbor; leave no partial output on rejection.
    with TemporaryDirectory(prefix=".pivot-candidate-", dir=output.parent) as temp:
        build_root = Path(temp) / "candidate"
        build_root.mkdir(mode=0o700)
        name = filename(version)
        entries = [("manifest.json", raw_source), *(("files/" + p, data) for p, data in sorted(cold.items()))]
        source_size, source_sha = write_tar(build_root / name, entries, MAX_SNAPSHOT)
        document = {
            "v": 1, "source": NATIVE, "repository": REPOSITORY, "repository_id": REPOSITORY_ID,
            "tag": "v" + version, "commit": commit, "tree": tree, "version": version, "sequence": sequence,
            "source_name": name, "source_sha256": source_sha, "source_size": source_size,
            "foundation": base,
        }
        if cold_only:
            document.update(source=COLD, schema=SCHEMA, worker_protocol=WORKER_PROTOCOL,
                            previous_index_sha256=verified_previous_sha256, published_at=issued,
                            run_id=run_id, run_attempt=run_attempt)
        else:
            pending = build_root / "payload.tar"
            update_size, update_sha = write_tar(pending, sorted(slot.items()), MAX_ARCHIVE)
            pending.rename(build_root / (update_sha + ".tar"))
            document.update(manifest={
                "v": 1, "channel": "stable", "version": version, "build_id": commit, "sequence": sequence,
                "published_at": issued, "expires_at": FOREVER, "os": "linux", "arch": "amd64",
                "schema": SCHEMA, "worker_protocol": WORKER_PROTOCOL, "updater_protocol": 1,
                "archive_size": update_size, "archive_sha256": update_sha, "files": file_table(slot),
            }, compat=compat, notes=notes)
        raw = canonical_json(document)
        candidate_index(raw, version, now)
        predecessor_bytes(before, document, now, allow_foundation_change=update_baseline)
        put(build_root / INDEX, raw)
        build_root.rename(output)
    return sha(raw)


def local_assets(directory, version):
    require(directory.absolute() == directory.resolve(strict=True) and directory.is_dir(),
            "expected an independent physical candidate directory")
    doc, manifest = candidate_index(read_file(directory / INDEX, INDEX_LIMIT), version, datetime.now(timezone.utc))
    source = doc["source_name"]
    caps = {source: MAX_SNAPSHOT, INDEX: INDEX_LIMIT, BUNDLE: BUNDLE_LIMIT}
    expected = {source: (doc["source_size"], doc["source_sha256"])}
    if manifest is not None:
        name = manifest.archive_sha256 + ".tar"
        caps[name] = MAX_ARCHIVE
        expected[name] = (manifest.archive_size, manifest.archive_sha256)
    require({p.name for p in directory.iterdir()} == caps.keys(), "missing or unexpected candidate assets")
    measured = {name: measure(directory / name, cap) for name, cap in caps.items()}
    require(all(measured[k] == v for k, v in expected.items()), "payload bytes did not match release index")
    return doc, manifest, measured


class GitHubReads:
    """Use the selected gh identity for every API call, including paginated run discovery."""

    def __init__(self, gh):
        self.gh = gh

    def api(self, path=""):
        return gh_api(self.gh, path)


def run_gh(binary, *args, timeout=60):
    result = subprocess.run([str(binary), *args], capture_output=True, check=False, timeout=timeout,
                            stdin=subprocess.DEVNULL, env=dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1"))
    # Do not echo token-bearing diagnostics or short-lived URL queries.
    require(result.returncode == 0, "GitHub CLI did not verify " + " ".join(args[:2]))
    return result.stdout


def verify_actions(gh, directory, doc):
    tag, commit = doc["tag"], doc["commit"]
    require(len(read_file(directory / BUNDLE, BUNDLE_LIMIT).splitlines()) == 1, "expected a single build proof")
    identity = f"https://github.com/{REPOSITORY}/{WORKFLOW}@refs/tags/{tag}"
    raw = run_gh(gh, "attestation", "verify", str(directory / INDEX), "--repo", REPOSITORY,
                 "--bundle", str(directory / BUNDLE), "--predicate-type", PREDICATE,
                 "--cert-oidc-issuer", "https://token.actions.githubusercontent.com",
                 "--signer-workflow", f"{REPOSITORY}/{WORKFLOW}",
                 "--signer-digest", commit, "--source-ref", f"refs/tags/{tag}", "--source-digest", commit,
                 "--deny-self-hosted-runners", "--format", "json")
    require(0 < len(raw) <= 4 * MIB, "invalid verifier output")
    records = json.loads(raw)
    require(isinstance(records, list) and len(records) == 1, "expected one verified Actions proof")
    result = records[0]["verificationResult"]
    cert, statement = result["signature"]["certificate"], result["statement"]
    require(cert["sourceRepositoryIdentifier"] == str(REPOSITORY_ID)
            and cert["sourceRepositoryURI"] == f"https://github.com/{REPOSITORY}"
            and cert["sourceRepositoryDigest"] == commit and cert["sourceRepositoryRef"] == f"refs/tags/{tag}"
            and cert["buildSignerURI"] == identity and bool(result["verifiedTimestamps"])
            and statement["predicateType"] == PREDICATE
            and statement["subject"] == [{"name": INDEX, "digest": {"sha256": sha(read_file(directory / INDEX, INDEX_LIMIT))}}],
            "verified proof identity or named subject does not match this build")
    return statement


def verify_candidate_batch(remote, doc, statement, run_id):
    try:
        bootstrap.bind_candidate_proof(statement, doc, run_id)
        bootstrap.current_candidate_run(remote.api, run_id, doc["tag"], doc["commit"], listing=remote.api)
    except bootstrap.Blocked as error:
        raise UpdateError(str(error)) from error


def verify_candidate_tag(remote, doc):
    repo = remote.api()
    require((repo.get("id"), repo.get("full_name"), repo.get("private"), repo.get("archived"), repo.get("visibility"))
            == (REPOSITORY_ID, REPOSITORY, False, False, "public"), "release repository identity or visibility changed")
    tag = doc["tag"]
    ref = remote.api(f"/git/ref/tags/{tag}")
    target = ref.get("object") or {}
    require(ref.get("ref") == f"refs/tags/{tag}" and target.get("type") == "tag",
            "GitHub tag is missing or not annotated")
    annotation = remote.api("/git/tags/" + oid(target.get("sha")))
    target = annotation.get("object") or {}
    require(annotation.get("tag") == tag and target.get("type") == "commit" and target.get("sha") == doc["commit"],
            "GitHub tag does not pin the native payload commit")
    commit = remote.api("/git/commits/" + doc["commit"])
    require(commit.get("sha") == doc["commit"] and (commit.get("tree") or {}).get("sha") == doc["tree"],
            "GitHub tag does not pin the native payload tree")


def git_blob_sha(raw):
    return sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw,
                usedforsecurity=False).hexdigest()


def remote_tree(remote, tree):
    doc = remote.api("/git/trees/" + oid(tree))
    entries = doc.get("tree")
    require(doc.get("sha") == tree and isinstance(entries, list) and doc.get("truncated") is False
            and all(isinstance(entry, dict) and isinstance(entry.get("path"), str) for entry in entries),
            "invalid GitHub tree while checking committed declaration")
    return entries


def remote_tree_entry(entries, name, kind=None):
    matches = [entry for entry in entries if entry.get("path") == name]
    require(len(matches) <= 1, "duplicate GitHub tree entry while checking committed declaration")
    if not matches:
        return None
    entry = matches[0]
    if kind is not None:
        require(entry.get("type") == kind
                and (kind != "tree" or entry.get("mode") == "040000")
                and isinstance(entry.get("sha"), str),
                f"invalid GitHub tree entry {name} while checking committed declaration")
    return entry


def remote_declaration_kind(remote, doc):
    commit = remote.api("/git/commits/" + oid(doc["commit"]))
    require(commit.get("sha") == doc["commit"] and isinstance(commit.get("tree"), dict)
            and commit["tree"].get("sha") == doc["tree"],
            "remote commit does not pin the declaration tree")
    tree = doc["tree"]
    for name in ("packaging", "release"):
        entry = remote_tree_entry(remote_tree(remote, tree), name, "tree")
        require(entry is not None, "remote commit lacks packaging/release while checking declaration")
        tree = oid(entry["sha"])
    entries = remote_tree(remote, tree)
    declarations = {}
    for label, filename, expected in (
            (FOUNDATION_ONLY, DECLARATION.rsplit("/", 1)[1], b"foundation-only\n"),
            (UPDATE_BASELINE, UPDATE_DECLARATION.rsplit("/", 1)[1], b"update-baseline\n")):
        matches = [entry for entry in entries if entry.get("path") == filename]
        require(len(matches) <= 1, "duplicate GitHub declaration entry")
        if not matches:
            declarations[label] = False
            continue
        entry = matches[0]
        require(entry.get("mode") == "100644" and entry.get("type") == "blob"
                and entry.get("sha") == git_blob_sha(expected),
                f"invalid remote {label} declaration")
        declarations[label] = True
    require(not (declarations[FOUNDATION_ONLY] and declarations[UPDATE_BASELINE]),
            "foundation-only and update-baseline declarations are mutually exclusive")
    if declarations[FOUNDATION_ONLY]:
        return FOUNDATION_ONLY
    return UPDATE_BASELINE if declarations[UPDATE_BASELINE] else "normal"


def verify_remote(remote, doc, measured, *, latest=False, cold_candidate=False):
    require((cold_candidate and not latest and doc["source"] == COLD and len(measured) == 3)
            or (not cold_candidate and doc["source"] == NATIVE and len(measured) == 4),
            "formal Release requires the normal four assets")
    names = {doc["source_name"], INDEX, BUNDLE}
    if not cold_candidate:
        names.add(doc["manifest"]["archive_sha256"] + ".tar")
    require(measured.keys() == names and measured[doc["source_name"]] == (doc["source_size"], doc["source_sha256"]),
            "wrong remote verification asset set")
    verify_candidate_tag(remote, doc)
    tag = doc["tag"]
    if cold_candidate:
        return  # There is deliberately no candidate Release.
    release = remote.api(f"/releases/tags/{tag}")
    require(release.get("draft") is False and release.get("prerelease") is False
            and release.get("immutable") is True and release.get("tag_name") == tag
            and release.get("html_url") == f"https://github.com/{REPOSITORY}/releases/tag/{tag}"
            and bool(stamp(release.get("published_at"))), "not a published immutable stable GitHub Release")
    assets = release.get("assets")
    require(isinstance(assets, list) and len(assets) == len(measured) and all(isinstance(a, dict) for a in assets),
            "unexpected published release assets")
    for asset in assets:
        name = asset.get("name")
        require(name in measured and asset.get("state") == "uploaded"
                and asset.get("browser_download_url") == f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}",
                "unexpected published asset identity")
        size, checksum = measured[name]
        require(asset.get("size") == size and asset.get("digest") == "sha256:" + checksum,
                "published asset metadata does not match the local evidence")
    require({a["name"] for a in assets} == measured.keys(), "duplicate asset name in immutable release")
    if latest:
        top = remote.api("/releases/latest")
        require(integer(release.get("id")) == integer(top.get("id")) and top.get("tag_name") == tag
                and top.get("immutable") is True, "previous release is not the current immutable stable release")


def verify_cold_previous(remote, gh, directory, doc):
    """Fetch only the pinned index and proof; never download the predecessor payloads."""
    latest = remote.api("/releases/latest")
    tag = latest.get("tag_name")
    require(isinstance(tag, str) and tag.startswith("v") and latest.get("immutable") is True
            and latest.get("draft") is False and latest.get("prerelease") is False,
            "candidate needs an immutable stable Latest")
    version_order(tag[1:])
    assets = latest.get("assets")
    require(isinstance(assets, list) and len(assets) == 4, "previous release must have four assets")
    directory.mkdir(mode=0o700)
    for name, bound in ((INDEX, INDEX_LIMIT), (BUNDLE, BUNDLE_LIMIT)):
        match = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name]
        require(len(match) == 1 and match[0].get("state") == "uploaded"
                and integer(match[0].get("size"), limit=bound)
                and (name != INDEX or match[0].get("digest") == "sha256:" + doc["previous_index_sha256"]),
                "missing or wrong immutable predecessor evidence")
        run_gh(gh, "release", "download", tag, "--repo", REPOSITORY, "--pattern", name, "--dir", str(directory))
    require(verify_previous(directory, tag[1:], gh) == doc["previous_index_sha256"],
            "wrong verified immutable predecessor index")
    predecessor(directory / INDEX, doc, datetime.now(timezone.utc))


def verify(directory, version, gh, *, released, approved_run=None, repo=None):
    gh = gh.resolve(strict=True)
    require(gh.is_file() and os.access(gh, os.X_OK), "use a trusted system GitHub CLI binary")
    doc, manifest, measured = local_assets(directory, version)
    require(not released or manifest is not None, "foundation-only is not a formal Release")
    statement = verify_actions(gh, directory, doc)
    if not released:
        remote = GitHubReads(gh)
        verify_candidate_batch(remote, doc, statement, approved_run)
        if manifest is not None:
            verify_candidate_tag(remote, doc)
    # Run the trusted tool's consumers, but bind all source bytes to the candidate checkout.
    # In particular, never import Python from an untrusted candidate or from its tar.
    tools = Path(__file__).resolve().parents[1]
    repo = tools if repo is None else repo.resolve(strict=True)
    require(git_id(repo, doc["commit"]) == doc["tree"] and not git(repo, "status", "--porcelain"),
            "recheck on the exact clean native release checkout")
    require_artifact_declaration(repo, doc, manifest)
    installer = bootstrap
    require(Path(installer.__file__).resolve() == tools / "install/pivot.py", "trusted native bootstrap missing")
    candidate_bootstrap = git(repo, "cat-file", "blob", doc["commit"] + ":install/pivot.py")
    args = SimpleNamespace(github_stable=manifest is not None, github_candidate=directory if manifest is None else None,
                           version=version, build_commit=doc["commit"], build_tree=doc["tree"],
                           bootstrap_sha256=sha(candidate_bootstrap))
    with TemporaryDirectory(prefix="pivot-native-stage-") as temp:
        root = Path(temp).resolve(strict=True)
        cold = root / "cold"
        cold.mkdir(mode=0o700)
        try:
            installer.unpack_native_content(args, cold, doc, directory / doc["source_name"],
                                            bootstrap=candidate_bootstrap)
        except installer.Blocked as error:
            raise UpdateError("first-install snapshot rejected by the actual bootstrap") from error
        if manifest is None:
            verify_remote(remote, doc, measured, cold_candidate=True)
            verify_cold_previous(remote, gh, root / "previous", doc)
            verify_candidate_batch(remote, doc, statement, approved_run)
            return measured[INDEX][1]
        archive, payload = root / "archive.tar", root / "app"
        with open(directory / (manifest.archive_sha256 + ".tar"), "rb", opener=_regular_open) as incoming:
            stage_archive(incoming, manifest, archive, payload)
        check_web_slot(payload, doc["commit"], dict(manifest.files))
    if not released:
        verify_candidate_batch(remote, doc, statement, approved_run)
    else:
        verify_remote(GitHubReads(gh), doc, measured)
        run_gh(gh, "release", "verify", doc["tag"], "--repo", REPOSITORY)
        for name in sorted(measured):
            run_gh(gh, "release", "verify-asset", doc["tag"], str(directory / name), "--repo", REPOSITORY)
    return measured[INDEX][1]


def verify_previous(directory, version, gh):
    gh = gh.resolve(strict=True)
    require(gh.is_file() and os.access(gh, os.X_OK), "use a trusted system GitHub CLI binary")
    require(directory.absolute() == directory.resolve(strict=True) and directory.is_dir()
            and {p.name for p in directory.iterdir()} == {INDEX, BUNDLE}, "expected only the previous index and proof")
    doc, manifest = index(read_file(directory / INDEX, INDEX_LIMIT), version, datetime.now(timezone.utc))
    verify_actions(gh, directory, doc)
    measured = {
        INDEX: measure(directory / INDEX, INDEX_LIMIT), BUNDLE: measure(directory / BUNDLE, BUNDLE_LIMIT),
        doc["source_name"]: (doc["source_size"], doc["source_sha256"]),
        manifest.archive_sha256 + ".tar": (manifest.archive_size, manifest.archive_sha256),
    }
    remote = GitHubReads(gh)
    verify_remote(remote, doc, measured, latest=True)
    require(remote_declaration_kind(remote, doc) in {"normal", UPDATE_BASELINE},
            "previous release has a conflicting committed declaration")
    run_gh(gh, "release", "verify", doc["tag"], "--repo", REPOSITORY)
    for name in (INDEX, BUNDLE):
        run_gh(gh, "release", "verify-asset", doc["tag"], str(directory / name), "--repo", REPOSITORY)
    return measured[INDEX][1]


def gh_api(gh, path, *, paginate=False):
    args = ["api", f"repos/{REPOSITORY}{path}"]
    if paginate:
        args += ["--paginate", "--slurp"]
    raw = run_gh(gh, *args)
    require(0 < len(raw) <= 8 * MIB, "invalid GitHub API response size")
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise UpdateError("invalid GitHub API response") from error


def gh_releases(gh):
    pages = gh_api(gh, "/releases?state=all&per_page=100", paginate=True)
    require(isinstance(pages, list) and pages and all(isinstance(page, list) for page in pages),
            "GitHub release history is incomplete")
    releases = [item for page in pages for item in page]
    require(all(isinstance(item, dict) for item in releases), "GitHub release metadata is invalid")
    return releases


def gh_release_for_tag(gh, tag):
    matches = [item for item in gh_releases(gh) if item.get("tag_name") == tag]
    require(len(matches) <= 1, "duplicate GitHub releases for " + tag)
    return matches[0] if matches else None


def tag_message(tag, previous):
    pin = {key: previous[key] for key in ("tag", "commit", "index_sha256", "bundle_sha256")}
    return f"Pivot {tag}\n\n" + canonical_json(pin).decode("ascii")


def tag_pin(message, version, commit):
    """Lock the previous release at tag creation, without a per-release source commit."""
    heading, _, data = message.rstrip("\n").partition("\n\n")
    require(heading == "Pivot v" + version and 0 < len(data) <= 1024, "missing protected predecessor pin")
    pin = obj(data.encode("ascii"), "tag commit index_sha256 bundle_sha256")
    require(pin["tag"].startswith("v") and version_order(pin["tag"][1:]) < version_order(version)
            and oid(pin["commit"]) != oid(commit), "previous release pin must advance stable tag and commit")
    digest(pin["index_sha256"])
    digest(pin["bundle_sha256"])
    return pin


def previous_pin(repo, commit, version, gh):
    # Existing protected builds predate tag pins. Only the committed file can select this format.
    if git(repo, "ls-tree", commit, "--", PIN):
        raw = git(repo, "cat-file", "blob", f"{commit}:{PIN}").decode("ascii")
        return tag_pin(f"Pivot v{version}\n\n{raw}", version, commit)
    ref = gh_api(gh, f"/git/ref/tags/v{version}")
    target = ref["object"]
    require(target["type"] == "tag", "candidate requires an annotated tag")
    annotation = gh_api(gh, "/git/tags/" + oid(target["sha"]))
    require(annotation["tag"] == "v" + version and annotation["object"]["sha"] == commit
            and annotation["object"]["type"] == "commit", "candidate tag changed")
    return tag_pin(annotation["message"], version, commit)


def verify_previous_latest(gh, pin):
    latest = gh_api(gh, "/releases/latest")
    require(latest["tag_name"] == pin["tag"] and latest["draft"] is False
            and latest["prerelease"] is False and latest["immutable"] is True,
            "current Latest is not the pinned immutable stable release")
    assets = {a["name"]: a for a in latest["assets"]}
    require(len(assets) == len(latest["assets"]) == 4, "previous asset set changed")
    for name, key in ((INDEX, "index_sha256"), (BUNDLE, "bundle_sha256")):
        require(assets[name]["state"] == "uploaded" and assets[name]["digest"] == "sha256:" + pin[key],
                "pinned previous release proof metadata changed")
    return integer(latest["id"])


def install_notes(repo, doc):
    """The release page is the independent source of the pinned bootstrap command."""
    commit = doc["commit"]
    checksum = sha(git(repo, "cat-file", "blob", commit + ":install/pivot.py"))
    return f"""Pivot {doc['tag']} · Linux x86_64 + systemd

已有兼容实例在工作台点击「更新并重启」。从 v0.1.35 及更早版本升级前请[检查重启权限和插件缓存](https://github.com/{REPOSITORY}/blob/{commit}/packaging/install/AGENT-INSTALL.md#已装实例的一次性权限修复)。

新装请将最后一行的地址换成已批准的主人专用内网入口，在空主机执行。入口需单独接入。

```sh
(
  set -eu
  dir=$(mktemp -d)
  trap 'rm -f "$dir/pivot.py" && rmdir "$dir"' EXIT
  curl -fsSL https://raw.githubusercontent.com/{REPOSITORY}/{commit}/install/pivot.py -o "$dir/pivot.py"
  echo '{checksum}  '"$dir/pivot.py" | sha256sum -c -
  sudo /usr/bin/python3 -I -B "$dir/pivot.py" --github-stable --version {doc['version']} --build-commit {commit} --build-tree {doc['tree']} --bootstrap-sha256 {checksum} --root /srv/pivot --mode intranet-http --origin http://pivot.example.com
)
```"""


def verify_draft(release, measured, tag):
    require(isinstance(release, dict) and release.get("draft") is True
            and release.get("prerelease") is False and release.get("tag_name") == tag
            and release.get("name") == tag, "GitHub draft Release identity does not match")
    release_id = integer(release.get("id"))
    assets = release.get("assets")
    require(isinstance(assets, list) and len(assets) == len(measured)
            and all(isinstance(asset, dict) for asset in assets),
            "draft Release asset set is incomplete")
    names = [asset.get("name") for asset in assets]
    require(all(isinstance(name, str) for name in names) and len(set(names)) == len(names)
            and set(names) == set(measured), "draft Release assets do not match the verified candidate")
    for asset in assets:
        name = asset["name"]
        size, checksum = measured[name]
        require(asset.get("state") == "uploaded" and asset.get("size") == size,
                "draft Release asset metadata does not match local evidence")
        digest_value = asset.get("digest")
        require(digest_value == "sha256:" + checksum,
                "draft Release asset digest does not match local evidence")
    return release_id


def promote(repo, version, commit, run_id, directory, gh, *, execute=False, confirm=None):
    version_order(version)
    oid(commit)
    integer(run_id)
    tag = "v" + version
    require(confirm is None or confirm == tag, "--confirm must exactly match the target tag")
    if execute:
        require(confirm == tag, "--execute requires --confirm " + tag)
    run_gh(gh, "auth", "status", "--hostname", "github.com")
    gh = gh.resolve(strict=True)
    require(gh.is_file() and os.access(gh, os.X_OK), "use a trusted system GitHub CLI binary")
    repo = repo.resolve(strict=True)
    require(repo.is_dir(), "candidate checkout is missing")
    doc, manifest, measured = local_assets(directory, version)
    require(doc["commit"] == commit and doc["tag"] == tag,
            "candidate index does not match the approved commit and tag")
    require(doc["source"] == NATIVE and manifest is not None and len(measured) == 4,
            "foundation-only candidates are never publishable")
    require(declaration_kind(repo, commit) == "normal",
            "promote publishes only normal candidates; foundation or update-baseline changes require isolated acceptance")
    require(git(repo, "rev-parse", "HEAD").decode().strip() == commit,
            "checkout is not the exact candidate commit")
    require(not git(repo, "status", "--porcelain"),
            "checkout must be clean before promotion")
    index_sha = verify(directory, version, gh, released=False, approved_run=run_id, repo=repo)
    require(index_sha == measured[INDEX][1], "verified candidate index changed during promotion")
    pin = previous_pin(repo, commit, version, gh)
    require(gh_release_for_tag(gh, tag) is None,
            f"Release or draft {tag} already exists; refusing to overwrite or reuse it")
    previous_id = verify_previous_latest(gh, pin)
    require(local_assets(directory, version)[2] == measured, "candidate bytes changed after verification")
    plan = {
        "tag": tag, "version": version, "commit": commit, "tree": doc["tree"], "run_id": run_id,
        "previous": pin["tag"] if pin else None,
        "assets": {name: {"size": size, "sha256": value}
                   for name, (size, value) in sorted(measured.items())},
    }
    if not execute:
        return index_sha, plan, False
    run_gh(gh, "release", "create", tag, "--repo", REPOSITORY, "--draft", "--verify-tag",
           "--latest=false", "--title", tag, "--notes", install_notes(repo, doc))
    draft = gh_release_for_tag(gh, tag)
    require(draft and draft["draft"] is True and not draft["assets"], "expected a new empty draft")
    release_id = integer(draft["id"])
    run_gh(gh, "release", "upload", tag, *(str(directory / name) for name in sorted(measured)),
           "--repo", REPOSITORY, timeout=1800)
    # Recheck live approval after the potentially long upload. Address the mutation by ID.
    bootstrap.current_candidate_run(GitHubReads(gh).api, run_id, tag, commit, listing=GitHubReads(gh).api)
    require(verify_previous_latest(gh, pin) == previous_id, "previous release changed during upload")
    require(verify_draft(gh_release_for_tag(gh, tag), measured, tag) == release_id, "draft ID changed")
    try:
        run_gh(gh, "api", f"repos/{REPOSITORY}/releases/{release_id}", "--method", "PATCH",
               "-F", "draft=false", "-F", "prerelease=false", "-f", "make_latest=true")
    except (UpdateError, subprocess.TimeoutExpired):
        # A lost response may follow a successful mutation. Only read, never send a second PATCH.
        observed = gh_release_for_tag(gh, tag)
        require(observed and observed["id"] == release_id and observed["draft"] is False,
                f"publication of {tag} unconfirmed; inspect release {release_id} before further action")
    published_sha = verify(directory, version, gh, released=True, repo=repo)
    require(published_sha == index_sha, "published index changed during verification")
    latest = gh_api(gh, "/releases/latest")
    require(isinstance(latest, dict) and integer(latest.get("id")) == release_id
            and latest.get("tag_name") == tag and latest.get("immutable") is True
            and latest.get("draft") is False and latest.get("prerelease") is False,
            "published Release is not the immutable stable Latest")
    return index_sha, plan, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    candidate = sub.add_parser("build", help="create candidate bytes; no GitHub operations or signing")
    candidate.add_argument("--repo", type=Path, default=Path("."))
    for name in ("dist", "wheels", "output"):
        candidate.add_argument("--" + name, type=Path, required=True)
    candidate.add_argument("--commit", required=True)
    candidate.add_argument("--version", required=True)
    candidate.add_argument("--sequence", type=int, default=1)
    candidate.add_argument("--previous-index", type=Path)
    candidate.add_argument("--notes", type=Path)
    candidate.add_argument("--verified-previous-sha256")
    candidate.add_argument("--run-id", type=int)
    candidate.add_argument("--run-attempt", type=int)
    kind = sub.add_parser("preflight-kind")
    kind.add_argument("--repo", type=Path, default=Path("."))
    kind.add_argument("--commit", required=True)
    kind.add_argument("--previous-index", type=Path, required=True)
    for name in ("verify-build", "verify-remote", "verify", "verify-previous"):
        proof = sub.add_parser(name)
        proof.add_argument("--repo", type=Path)
        proof.add_argument("--directory", required=True, type=Path)
        proof.add_argument("--version", required=True)
        proof.add_argument("--gh", required=True, type=Path)
        if name in ("verify-build", "verify-remote"):
            proof.add_argument("--run-id", type=int, required=name == "verify-build",
                               help="independently approved Actions run (mandatory for unpublished candidates)")
    pub = sub.add_parser("promote", help="inspect a legacy GitHub Release plan")
    pub.add_argument("--repo", required=True, type=Path)
    pub.add_argument("--version", required=True)
    pub.add_argument("--commit", required=True)
    pub.add_argument("--run-id", type=int, required=True)
    pub.add_argument("--directory", required=True, type=Path)
    pub.add_argument("--gh", required=True, type=Path)
    pub.add_argument("--execute", action="store_true")
    pub.add_argument("--confirm")
    args = parser.parse_args()
    if args.command == "promote" and args.execute:
        parser.error("legacy publishing retired. Use ./pivot release")
    try:
        if args.command == "preflight-kind":
            print(preflight_kind(args.repo, args.commit, args.previous_index))
            return
        if args.command == "build":
            checksum = build(args.repo, args.commit, args.version, args.dist, args.wheels, args.output,
                             args.sequence, args.previous_index, args.notes, run_id=args.run_id, run_attempt=args.run_attempt,
                             verified_previous_sha256=args.verified_previous_sha256)
            label = "UNPROVEN CANDIDATE"
        elif args.command == "promote":
            checksum, plan, executed = promote(
                args.repo, args.version, args.commit, args.run_id, args.directory, args.gh,
                execute=args.execute, confirm=args.confirm)
            if not executed:
                print(f"PROMOTION PLAN ONLY (no GitHub mutations): {plan['tag']} {plan['commit']} run {plan['run_id']}")
                if plan["previous"]:
                    print(f"previous immutable Latest: {plan['previous']}")
                for name, evidence in plan["assets"].items():
                    print(f"asset {name} size={evidence['size']} sha256={evidence['sha256']}")
            label = ("IMMUTABLE GITHUB RELEASE PROMOTED AND VERIFIED" if executed
                     else "NOT EXECUTED; VERIFIED PLAN ONLY")
        elif args.command == "verify-previous":
            checksum = verify_previous(args.directory, args.version, args.gh)
            label = "PREDECESSOR VERIFIED"
        else:
            # Normal verify-remote reads the immutable Release. A cold candidate has
            # no Release: recheck its annotated remote tag and verified live predecessor.
            released = args.command == "verify" or (args.command == "verify-remote" and
                       candidate_index(read_file(args.directory / INDEX, INDEX_LIMIT), args.version,
                                       datetime.now(timezone.utc))[1] is not None)
            checksum = verify(args.directory, args.version, args.gh, released=released,
                              approved_run=getattr(args, "run_id", None), repo=args.repo)
            label = "IMMUTABLE GITHUB RELEASE VERIFIED" if released else "ACTIONS BUILD VERIFIED; NOT RELEASED"
        print(f"{label}: {INDEX} sha256:{checksum}")
    except (UpdateError, OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError,
            subprocess.SubprocessError) as error:
        parser.exit(1, f"Pivot release refused: {error}\n")


if __name__ == "__main__":
    main()
