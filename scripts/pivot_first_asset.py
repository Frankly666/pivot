"""Cold-install artifacts only. No signing key, new runtime route or network fallback."""
from __future__ import annotations

from datetime import timedelta
from hashlib import sha256
from io import BytesIO
import json
import re
import stat
import tarfile

from pivot_release_update.manifest import UpdateError, canonical_json, digest, stamp, version_order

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
migrations/versions/0002_jobs_available_at.py migrations/versions/0003_scopes.py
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
        # Verify USTAR representability before requesting a signature.
        tarfile.TarInfo("files/" + name).tobuf(tarfile.USTAR_FORMAT)
    asset = json.loads(files["deploy/magpie-release.lock"])["assets"]["linux-x86_64"]
    require((asset["url"], asset["sha256"]) == (MAGPIE_URL, MAGPIE_SHA), "unapproved Magpie runtime")
    return bootstrap, files


def manifest(record, update, bootstrap, files, *, issued=None, expires=None):
    # Renewing a Web feed cannot replace or extend an immutable installation asset.
    start = update["published_at"] if issued is None else issued
    end = update["expires_at"] if expires is None else expires
    require(stamp(start) <= stamp(update["published_at"]) and stamp(start) < stamp(end)
            <= stamp(start) + timedelta(days=30), "invalid installation snapshot lifetime")
    raw = canonical_json({
        "v": 1, "purpose": "pivot-intranet-source-v1", "channel": "stable", "mode": "intranet-http",
        "version": record["version"], "build_id": record["commit"], "build_tree": record["tree"],
        "os": "linux", "arch": "x86_64", "sequence": update["sequence"], "published_at": start,
        "expires_at": end, "bootstrap_sha256": sha(bootstrap), "bootstrap_size": len(bootstrap),
        "magpie_url": MAGPIE_URL, "magpie_sha256": MAGPIE_SHA, "magpie_size": 98754722,
        "files": {name: sha(raw) for name, raw in files.items()},
        "file_sizes": {name: len(raw) for name, raw in files.items()},
    })
    require(len(raw) <= MIB, "first-install manifest exceeds bootstrap limit")
    return raw


def archive(stream, raw, signature, files):
    """Emit one canonical, directory-free USTAR, also used for independent reproduction."""
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as out:
        def add(path, data):
            member = tarfile.TarInfo(path)
            member.mode, member.size = 0o644, len(data)
            out.addfile(member, BytesIO(data))
        add("manifest.json", raw)
        add("manifest.sig", signature)
        for name, data in sorted(files.items()):
            add("files/" + name, data)
    require(0 < stream.tell() <= MAX_SNAPSHOT, "first-install archive exceeds bootstrap limit")


def verify_public(source, version, receipt, copy, sink):
    """Publisher only: reuse the fixed, unauthenticated transport and one safe CDN hop."""
    from pivot_release_update.github_source import _ASSETS, _cdn_location, _content_length
    name, size = filename(version), receipt["size"]
    require(type(size) is int and 0 < size <= MAX_SNAPSHOT and name == receipt["name"],
            "invalid approved first-install asset")

    def check(response):
        _content_length(response, size, exact=size)
        require(copy(response, sink, size) == digest(receipt["sha256"]),
                "public first-install bytes differ from the approved archive")

    with source._open(f"{_ASSETS}/v{version}/{name}") as response:
        if response.status != 302:
            return check(response)
        cdn = _cdn_location(response)
    with source._open(cdn) as response:
        check(response)
