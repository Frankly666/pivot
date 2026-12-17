"""Protected-tag gate for a successor. No tag, settings or release writes.

The release coordinator generates the small pin from an already verified stable
release with 'pin'; never ask an installed instance to configure or track it.
"""
import argparse
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from scripts.pivot_release import REPOSITORY, GitHubReads, canonical_json, git, obj, oid, read_file, require
from pivot_release_update.manifest import digest, integer, version_order

PIN = "packaging/release/native-previous.json"
INDEX, BUNDLE = "pivot-release.json", "pivot-release.jsonl"
LIMITS = {INDEX: 524288, BUNDLE: 1048576}
GH_ARCHIVE = "09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e"
GH_BINARY = "2b97bfda7384af0f6015b4dbe90e5179e85d875e0f074d83b29a38c62ac11bba"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verifier(bootstrap, root):
    """Only GitHub CLI's immutable official Linux x64 bytes, ephemeral, never system-installed."""
    def read(reply):
        require(reply.status == 200, "GitHub verifier archive unavailable")
        return reply.read(15257292)

    path = "/cli/cli/releases/download/v2.108.0/gh_2.108.0_linux_amd64.tar.gz"
    with bootstrap._official("github.com", path) as reply:
        if reply.status == 302:
            links = reply.headers.get_all("Location", [])
            require(len(links) == 1 and len(links[0]) <= 8192, "invalid CLI redirect")
            url = urlsplit(links[0])
            require(url.scheme == "https" and url.netloc == bootstrap.CDN and not url.fragment
                    and re.fullmatch(r"/github-production-release-asset/212613049/[a-zA-Z0-9_-]{1,128}", url.path),
                    "untrusted CLI redirect")
            with bootstrap._official(bootstrap.CDN, url.path + "?" + url.query) as target:
                raw = read(target)
        else:
            raw = read(reply)
    require(len(raw) == 15257291 and sha(raw) == GH_ARCHIVE, "wrong CLI archive")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        entry = tar.getmember("gh_2.108.0_linux_amd64/bin/gh")
        require(entry.isfile() and entry.size == 41722016, "unexpected GitHub verifier")
        binary = tar.extractfile(entry).read()
    require(sha(binary) == GH_BINARY, "wrong GitHub verifier")
    target = root / "verifier"
    with target.open("xb") as file:
        file.write(binary)
    target.chmod(0o500)
    return target


def pin_for(directory):
    index = read_file(directory / INDEX, LIMITS[INDEX])
    doc = obj(index)
    return {"tag": doc["tag"], "commit": oid(doc["commit"]), "index_sha256": sha(index),
            "bundle_sha256": sha(read_file(directory / BUNDLE, LIMITS[BUNDLE]))}


def parse_pin(raw, version, commit):
    pin = obj(raw, "tag commit index_sha256 bundle_sha256")
    require(pin["tag"].startswith("v") and (0, 1, 0) <= version_order(pin["tag"][1:]) < version_order(version)
            and oid(pin["commit"]) != oid(commit), "must advance stable tag and commit")
    digest(pin["index_sha256"])
    digest(pin["bundle_sha256"])
    return pin


def fetch(pin, directory, github, download):
    top = github.api("/releases/latest")
    tag = pin["tag"]
    require(top["tag_name"] == tag and top["immutable"] is True and top["prerelease"] is False
            and top["draft"] is False and len(top["assets"]) == 4, "previous release is not the pinned stable latest")
    for name, maximum in LIMITS.items():
        asset, = (item for item in top["assets"] if item["name"] == name)
        expected = pin["index_sha256" if name == INDEX else "bundle_sha256"]
        require(asset["state"] == "uploaded" and integer(asset["size"], limit=maximum)
                and asset["digest"] == "sha256:" + expected and asset["browser_download_url"]
                == f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}", "wrong proof metadata")
        download(asset, directory / name)
    require(pin_for(directory) == pin, "previous proof or index changed")


def bound_sequence(directory, pin):
    require(not directory.is_symlink() and set(p.name for p in directory.iterdir()) == set(LIMITS)
            and pin_for(directory) == pin, "previous bytes changed before packaging")
    return integer(obj(read_file(directory / INDEX, LIMITS[INDEX]))["sequence"]) + 1


def main():
    # Only a job-scoped, contents:read token is available to the hosted CLI.
    # Never inherit an alternate Git host, command config, proxy, or credential store.
    token = os.environ.pop("GH_TOKEN", None)
    home = os.environ["HOME"]
    os.environ.clear()
    os.environ.update(PATH="/usr/bin:/bin", HOME=home, GH_HOST="github.com", GH_NO_UPDATE_NOTIFIER="1",
                      GH_NO_EXTENSION_UPDATE_NOTIFIER="1", GH_PROMPT_DISABLED="1")
    from install import pivot
    from scripts.pivot_github_native_release import verify_previous

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("pin", "verify", "sequence"))
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    directory = args.directory.absolute()
    if args.mode == "pin":
        # The coordinator prepares this input for review; the next protected tag verifies it afresh.
        raw = canonical_json(pin_for(directory))
    else:
        ref = f"{oid(args.commit)}:{PIN}"
        require(0 < int(git(ROOT, "cat-file", "-s", ref)) <= 1024, "invalid predecessor pin size")
        raw = git(ROOT, "cat-file", "blob", ref)
    pin = parse_pin(raw, args.version, args.commit)
    if args.mode == "sequence":
        print(bound_sequence(directory, pin))
        return
    if args.mode == "verify":
        directory.mkdir(mode=0o700)
        fetch(pin, directory, GitHubReads(token), pivot._download_stable)
    with TemporaryDirectory(prefix="pivot-verifier-") as temp:
        binary = verifier(pivot, Path(temp))
        require(token, 'expected a release-coordinator read token')
        os.environ['GH_TOKEN'] = token
        try:
            actual = verify_previous(directory, pin["tag"][1:], binary)
        finally:
            del os.environ['GH_TOKEN']
        require(actual == pin["index_sha256"] and pin_for(directory) == pin, "previous index or proof changed")
    if args.mode == "pin":
        sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never echo CLI output, redirects or short-lived credentials.
        detail = str(exc).encode("ascii", "replace").decode("ascii").replace("\n", " ")[:160]
        sys.exit(f"Predecessor verification failed ({type(exc).__name__}: {detail}); do not package or promote.")
