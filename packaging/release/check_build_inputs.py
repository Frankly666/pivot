"""Offline checks for the protected tag build. Never resolve, install or approve dependencies."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
# Same one-wheel-per-line format as install/pivot.py:check_wheels. No pip directives or URLs.
WHEEL = re.compile(r"([a-z0-9][a-z0-9.-]*)==[a-zA-Z0-9.!+_-]+ --hash=sha256:([a-f0-9]{64})")
REGISTRIES = ("https://registry.npmjs.org/", "https://mirrors.tencent.com/npm/")


def wheel_rows(raw):
    rows = raw.decode("ascii").splitlines()
    if not rows or len(rows) > 1000 or len(raw) > 1024 * 1024 or not raw.endswith(b"\n") or b"\r" in raw:
        raise ValueError("expected a bounded LF-terminated wheel lock")
    names, digests = set(), set()
    for row in rows:
        match = WHEEL.fullmatch(row)
        if not match:
            raise ValueError("expected one exact wheel version and SHA-256 per line")
        name = re.sub(r"[-_.]+", "-", match[1]).lower()
        if name in names or match[2] in digests:
            raise ValueError("duplicate package or wheel digest")
        names.add(name)
        digests.add(match[2])
    return set(rows)


def check_python(build, runtime, approved_sha):
    if hashlib.sha256(build).hexdigest() != approved_sha:
        raise ValueError("CI lock does not match its independently approved SHA-256")
    # The delivery verifier separately checks the independently approved runtime digest.
    if not wheel_rows(runtime) < wheel_rows(build):
        raise ValueError("runtime lock must be a strict subset of the approved CI lock")


def pinned(path, record):
    name = path.rsplit("node_modules/", 1)[-1]
    version = record.get("version")
    if (not path.startswith("node_modules/") or record.get("link") or record.get("inBundle")
            or not re.fullmatch(r"(?:@[\w.-]+/)?[\w.-]+", name, re.ASCII)
            or not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+[-a-zA-Z0-9.]*", version, re.ASCII)):
        return False
    suffix = f"{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
    if record.get("resolved") not in {origin + suffix for origin in REGISTRIES}:
        return False
    sri = record.get("integrity")
    if not isinstance(sri, str) or not re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", sri):
        return False
    return base64.b64encode(base64.b64decode(sri[7:])).decode() == sri[7:]


def check_web(lock):
    packages = lock.get("packages")
    if lock.get("lockfileVersion") != 3 or not isinstance(packages, dict) or "" not in packages or len(packages) < 2:
        raise ValueError("expected a complete npm v3 lock")
    bad = [k for k, record in packages.items() if k and (not isinstance(record, dict) or not pinned(k, record))]
    if bad:
        raise ValueError(f"{len(bad)} npm records missing an approved URL or exact SHA-512 integrity")


def main():
    release = ROOT / "packaging/release"
    problems = []
    try:
        check_python((release / "python-linux-amd64.lock").read_bytes(),
                     (release / "python-runtime-linux-amd64.lock").read_bytes(),
                     os.environ.get("PIVOT_CI_PYTHON_LOCK_SHA256"))
    except (OSError, ValueError) as exc:
        problems.append(str(exc))
    try:
        check_web(json.loads((ROOT / "frontend/package-lock.json").read_bytes()))
    except (OSError, ValueError) as exc:
        problems.append(str(exc))
    for problem in problems:
        print(problem, file=sys.stderr)
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
