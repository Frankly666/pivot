"""Prepare local, non-publishable Pivot Web review inputs from two existing builds.

No network, source builds, key lookup, signing, staging, upload, or activation.
"""
import argparse
import hashlib
import io
import itertools
import json
import os
import re
import stat
import subprocess
import tarfile
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from . import launch_managed_web as launch, stage_release as stage

MAX_FILE = 16 * 1024 * 1024
MAX_INPUT = 64 * 1024 * 1024
MAX_FILES = 4000
ASSET = re.compile(r"/pivot2/assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,149}\.(?:js|css|svg|png|woff2?)")
PATH_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}")
SHA = re.compile(r"[a-f0-9]{40}")
DISCLOSURES = ("Multica/LICENSE", "Multica/NOTICE", "npm-licenses.txt", "scope.txt")
REVIEW_ONLY_TITLE = "Pivot Linux Web (unsigned review)"
REVIEW_ONLY_SUMMARY = "Not for install, upgrade, signing, or distribution."
FONT_LINKS = {"https://fonts.googleapis.com", "https://fonts.gstatic.com"}
HTML_TAGS = {
    "html": {"lang", "data-theme"}, "head": set(), "title": set(), "body": set(),
    "div": {"id"}, "meta": {"charset", "name", "content"},
    "link": {"rel", "href", "crossorigin"}, "script": {"type", "src", "crossorigin"},
}
BASE_PREFIXES = ("agent", "migrations", "pivot_worker", "plugins", "tools", "alembic.ini",
                 "pyproject.toml", "deploy/magpie-release.lock")
RUNTIME_TOOLS = {"stage_release.py", "launch_managed_web.py", "check_release_publication.py",
                 "release_monitor.py", "first_install.py", "activation_receipt.py", "frontend_switch.py"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii")


def require(ok, reason):
    stage.require(ok, reason)


def valid_path(name):
    return isinstance(name, str) and 0 < len(name) <= 320 and all(
        PATH_PART.fullmatch(part) for part in name.split("/")
    )


def git_at(checkout, *args):
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_NO_REPLACE_OBJECTS": "1",
           "GIT_NO_LAZY_FETCH": "1", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_TERMINAL_PROMPT": "0",
           "GIT_ALLOW_PROTOCOL": "", "GIT_OPTIONAL_LOCKS": "0"}
    return subprocess.run(
        ["git", "-C", str(checkout), *args], env=env, check=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
    ).stdout


def object_map(repo, commit, tree):
    require(SHA.fullmatch(commit) and SHA.fullmatch(tree), "Use full commit and tree SHAs")
    require(git_at(repo, "cat-file", "-t", commit) == b"commit\n"
            and git_at(repo, "rev-parse", commit + "^{tree}").strip() == tree.encode(),
            "Commit and tree do not match")
    result = {}
    records = git_at(repo, "ls-tree", "-r", "-z", tree, "--", *launch.ROOT_PACKAGES, *BASE_PREFIXES)
    require(len(records) <= 1024 * 1024 and records.count(b"\0") <= MAX_FILES, "Excessive Git input")
    for row in records.split(b"\0"):
        if not row:
            continue
        info, raw_name = row.split(b"\t", 1)
        mode, kind, oid = info.split()
        name = raw_name.decode("utf-8")
        result[name] = (mode, kind, oid.decode("ascii"))
    return result


def git_blob(repo, objects, name, limit):
    mode, kind, oid = objects.get(name, (None, None, None))
    require(mode in {b"100644", b"100755"} and kind == b"blob", "Expected a regular Git blob")
    size = int(git_at(repo, "cat-file", "-s", oid))
    require(0 <= size <= limit, "Git input too large")
    value = git_at(repo, "cat-file", "blob", oid)
    require(len(value) == size, "Short Git object")
    return value


def read_file(path, cap):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= cap,
            "Expected a bounded regular file")
    with open(path, "rb", opener=lambda n, f: os.open(n, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
        after = os.fstat(stream.fileno())
        require((before.st_dev, before.st_ino, before.st_size) == (after.st_dev, after.st_ino, after.st_size),
                "Input changed")
        contents = stream.read(cap + 1)
        require(len(contents) == after.st_size, "Input changed while reading")
        return contents


def vetted_frontend(directory, *, includes_notices=False):
    stage.private_root(directory)
    dirs = {entry.name for entry in itertools.islice(directory.iterdir(), 4)}
    expected = {"index.html", "assets"} | ({"notices"} if includes_notices else set())
    require(dirs == expected, "Unexpected Web build structure")
    assets = directory / "assets"
    stage.private_root(assets)
    files = {"frontend/dist/index.html": read_file(directory / "index.html", 128 * 1024)}
    remaining = MAX_INPUT - len(files["frontend/dist/index.html"])
    for file in assets.iterdir():
        require(len(files) < MAX_FILES and ASSET.fullmatch("/pivot2/assets/" + file.name),
                "Unexpected Web asset")
        value = read_file(file, min(remaining, MAX_FILE))
        require(value, "Empty Web asset")
        files["frontend/dist/assets/" + file.name] = value
        remaining -= len(value)
    return files


class WebReferences(HTMLParser):
    def __init__(self, files):
        super().__init__()
        self.files = files
        self.entry = []
        self.references = set()
        self.font_hosts = set()

    def local(self, url, suffix):
        require(type(url) is str and ASSET.fullmatch(url) and url.endswith(suffix),
                "Nonlocal or unexpected Web asset reference")
        name = "frontend/dist" + url.removeprefix("/pivot2")
        require(name in self.files, "Referenced Web asset is missing")
        self.references.add(name)
        return name

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        require(tag in HTML_TAGS and a.keys() <= HTML_TAGS[tag] and len(a) == len(attrs),
                "Unexpected active HTML tag or attribute")
        if tag == "script":
            require(a.get("type") == "module" and "src" in a, "Expected an external module file")
            self.entry.append(self.local(a["src"], ".js"))
        if tag == "link":
            href, rel = a.get("href"), a.get("rel")
            if rel in {"modulepreload", "stylesheet"} and isinstance(href, str) and href.startswith("/"):
                self.local(href, ".js" if rel == "modulepreload" else ".css")
            elif rel == "preconnect" and href in FONT_LINKS:
                self.font_hosts.add(href)
            elif rel == "stylesheet" and isinstance(href, str) and href.startswith("https://fonts.googleapis.com/css2?"):
                self.font_hosts.add("https://fonts.googleapis.com")
            else:
                require(rel == "icon" and href == "data:,", "Unexpected external HTML link")

    def handle_data(self, data):
        if self.cdata_elem == "script":
            require(not data.strip(), "Inline script is not allowed")


def read_disclosures(directory):
    stage.private_root(directory)
    require({p.name for p in itertools.islice(directory.iterdir(), 4)} == {"Multica", "npm-licenses.txt", "scope.txt"},
            "Unexpected disclosure files")
    upstream = stage.private_root(directory / "Multica")
    require({p.name for p in itertools.islice(upstream.iterdir(), 3)} == {"LICENSE", "NOTICE"},
            "Unexpected upstream disclosure files")
    result = {f"frontend/dist/notices/{n}": read_file(directory / n, 1024 * 1024) for n in DISCLOSURES}
    require(all(result.values()), "Empty disclosure")
    return result


def basis_digest(repo, objects, path):
    stage.private_root(path.parent)
    raw = read_file(path, 128 * 1024)
    doc = stage.canonical(raw)
    require(set(doc) == {"v", "target", "files", "wheels", "requirements_sha256"}
            and stage.positive(doc["v"], 1) and doc["target"] == "linux-amd64-cp312"
            and isinstance(doc["files"], dict) and isinstance(doc["wheels"], dict)
            and 0 < len(doc["wheels"]) <= 200 and isinstance(doc["requirements_sha256"], str)
            and stage.HEX.fullmatch(doc["requirements_sha256"]), "Expected a Linux foundation candidate")
    basis_paths = set(launch.FOUNDATION_RESOURCES)
    basis_paths |= {name for name in objects if name.startswith("tools/") and name.endswith(".py")
                    and name.split("/")[-1] in RUNTIME_TOOLS}
    require(basis_paths <= doc["files"].keys() and 0 < len(doc["files"]) <= 512,
            "Foundation candidate is incomplete")
    for name, sha in doc["files"].items():
        require(valid_path(name) and name in objects and isinstance(sha, str) and stage.HEX.fullmatch(sha)
                and (name.startswith(("agent/", "migrations/", "pivot_worker/", "plugins/", "tools/"))
                     or name in {"alembic.ini", "pyproject.toml", "deploy/magpie-release.lock"})
                and digest(git_blob(repo, objects, name, MAX_FILE)) == sha, "Foundation source mismatch")
    for name, sha in doc["wheels"].items():
        require(valid_path(name) and "/" not in name and name.endswith(".whl") and isinstance(sha, str)
                and stage.HEX.fullmatch(sha), "Unexpected wheel digest")
    return digest(raw)


def archive(files):
    require(len(files) <= MAX_FILES and {"frontend/dist/index.html", "pivot_app/main.py"} <= files.keys()
            and all(valid_path(name) and name.startswith(stage.ROOTS) for name in files),
            "Unexpected release paths")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT, encoding="ascii") as tar:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mtime, entry.mode = len(data), 0, 0o644
            tar.addfile(entry, io.BytesIO(data))
    require(buf.tell() <= stage.MAX_ARCHIVE, "Archive exceeds the updater limit")
    return buf.getvalue()


def note_fields(title, summary):
    def printable(value, length):
        return isinstance(value, str) and 0 < len(value) <= length and value == value.strip() and value.isprintable()
    require(printable(title, 160) and printable(summary, 2048), "Expected bounded printable release notes")
    require(title != REVIEW_ONLY_TITLE and summary != REVIEW_ONLY_SUMMARY, "Explicit release notes cannot reuse review placeholders")


def build(checkout, commit, tree, dist, rebuilt, notices, basis, output, release_metadata=None):
    out = stage.private_root(output.parent) / output.name
    require(output.name not in {"", ".", ".."} and not os.path.lexists(out), "Specify a new output directory")
    require(not dist.samefile(rebuilt), "Provide two separate Web build directories")
    objects = object_map(checkout, commit, tree)
    files = vetted_frontend(dist)
    require(files == vetted_frontend(rebuilt), "Web build bytes differ")
    refs = WebReferences(files)
    refs.feed(files["frontend/dist/index.html"].decode("utf-8"))
    refs.close()
    require(len(refs.entry) == 1, "Expected one real module entry")
    foundation = basis_digest(checkout, objects, basis)
    remaining = MAX_INPUT
    product = {n for n in objects if n.split("/")[0] in launch.ROOT_PACKAGES and n.endswith(".py")}
    require({f"{package}/__init__.py" for package in launch.ROOT_PACKAGES} <= product and len(product) < MAX_FILES,
            "Missing or excessive Python packages")
    for name in sorted(product):
        require(valid_path(name), "Unexpected source path")
        files[name] = git_blob(checkout, objects, name, min(remaining, MAX_FILE))
        remaining -= len(files[name])
    files.update(read_disclosures(notices))
    m_schema = "0002"
    require({n for n in objects if n.startswith("migrations/versions/") and n.endswith(".py")} ==
            {"migrations/versions/0001_initial_9_tables.py", "migrations/versions/0002_jobs_available_at.py"},
            "Review compatibility before changing the migration history")
    index_digest = digest(files["frontend/dist/index.html"])
    entry_digest = digest(files[refs.entry[0]])
    main = "/pivot2" + refs.entry[0].removeprefix("frontend/dist")
    status = "unreviewed"
    title, summary = REVIEW_ONLY_TITLE, REVIEW_ONLY_SUMMARY
    if release_metadata is not None:
        stage.private_root(release_metadata.parent)
        spec = stage.canonical(read_file(release_metadata, 8192))
        require(spec.keys() == {"v", "scope", "title", "summary"} and stage.positive(spec["v"], 1)
                and spec["scope"] == "initial-install-only", "Only explicit first-install metadata is currently supported")
        title, summary = spec["title"], spec["summary"]
        note_fields(title, summary)
        # This is the maintainer's proposed compatibility declaration. The
        # draft is still unsigned and requires independent release approval.
        status = "reviewed"
    files["pivot_app/release_base.json"] = canonical({"v": 1, "base_sha256": foundation})
    files["pivot_app/release_compat.json"] = canonical(
        {"v": 1, "status": status, "upgrade": "blocked", "initial_install_only": True,
         "schema": m_schema, "worker_protocol": 1, "updater_protocol": 1, "build_id": commit,
         "entry": main, "entry_sha256": entry_digest, "index_sha256": index_digest}
    )
    files["pivot_app/release_notes.json"] = canonical(
        {"v": 1, "build_id": commit, "title": title, "summary": summary}
    )
    for name, limit in stage.SIDECARS.values():
        require(0 < len(files[name]) <= limit, "Sidecar exceeds the updater limit")
    payload = archive(files)
    sha = digest(payload)
    hashes = {name: digest(data) for name, data in files.items()}
    manifest = canonical(
        {"v": 1, "version": None, "sequence": None, "published_at": None, "expires_at": None,
         "channel": "stable", "build_id": commit, "schema": m_schema, "os": "linux", "arch": "amd64",
         "worker_protocol": 1, "updater_protocol": 1, "archive_size": len(payload),
         "archive_sha256": sha, "files": hashes}
    )
    require(len(manifest) <= 262144 and stage.canonical(manifest).keys() == stage.FIELDS,
            "Draft exceeds the updater limit or contract")
    proof = canonical({
        "state": "unsigned_review_only", "build_id": commit, "tree": tree,
        "archive_sha256": sha, "archive_size": len(payload), "draft_sha256": digest(manifest),
        "foundation_candidate_sha256": foundation, "file_count": len(hashes), "entry": main,
        "entry_sha256": entry_digest, "index_sha256": index_digest,
        "local_html_assets": {name: hashes[name] for name in refs.references},
        "external_font_origins": sorted(refs.font_hosts),
        "limitations": ["build provenance must be established independently", "not production foundation attestation",
                        "disclosures do not verify distribution rights", "not signed, published, or an update test"],
    })
    with tempfile.TemporaryDirectory(prefix=".unsigned-", dir=out.parent) as work:
        tmp = Path(work)
        for name, value in [(sha + ".tar", payload), ("manifest.UNSIGNED.json", manifest), ("evidence.json", proof)]:
            with (tmp / name).open("xb") as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(value)
        out.mkdir(mode=0o700)
        try:
            tmp.replace(out)
        except (OSError, KeyboardInterrupt):
            out.rmdir()
            raise
    return json.loads(proof)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("checkout", "dist", "rebuilt", "notices", "basis", "output"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--release-metadata", type=Path, help="explicit maintainer first-install notes; never authorizes publication")
    p.add_argument("--commit", required=True)
    p.add_argument("--tree", required=True)
    try:
        print(json.dumps(build(**vars(p.parse_args(argv))), sort_keys=True))
    except (OSError, ValueError, OverflowError, TypeError, subprocess.SubprocessError, stage.Mismatch) as exc:
        p.exit(2, f"Unsigned inputs rejected: {exc}\n")


if __name__ == "__main__":
    main()
