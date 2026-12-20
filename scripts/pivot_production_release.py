#!/usr/bin/env python3
"""Build the committed application and update one existing production installation."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".artifacts/release"
SERVICE = "deploy/production.py"
RUNTIME = ("agent", "plugins", "skills", "pivot_ai", "pivot_app", "pivot_cloud", "pivot_im",
           "pivot_ledger", "pivot_loop", "pivot_release_update", "pivot_tools", "pivot_worker",
           "migrations", "alembic.ini", "pyproject.toml", SERVICE)
INPUTS = (*RUNTIME, "frontend", "scripts", "tests", "deploy", "packaging", ".github", "install")
ENV = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR", "LC_ALL", "SYSTEMROOT") if k in os.environ}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(cmd, *, cwd=ROOT, env=ENV, data=None, timeout=1800):
    result = subprocess.run(cmd, cwd=cwd, env=env, input=data, capture_output=True, timeout=timeout)
    if result.returncode:
        # Never replay command lines, remote diagnostics or unsanitized test output.
        raise RuntimeError(f"{Path(cmd[0]).name} failed ({result.returncode})")
    return result.stdout


def git(*args):
    return run(["git", "--no-replace-objects", *args])


def checkout():
    require(not git("status", "--porcelain", "-uno"), "tracked changes must be reviewed before release")
    require(not git("ls-files", "--others", "--exclude-standard", "--", *INPUTS),
            "untracked build, deployment or test inputs")
    return git("rev-parse", "--verify", "HEAD^{commit}").decode().strip()


def package(tree, archive):
    """Fixed ordering, owners, modes and timestamps. Only tracked runtime and fresh Vite output."""
    files = []
    for item in (*RUNTIME, "frontend/dist"):
        path = tree / item
        if path.is_dir():
            files.extend(p for p in path.rglob("*") if not p.is_dir())
        else:
            files.append(path)
    with tarfile.open(archive, "x:", format=tarfile.PAX_FORMAT) as output:
        for path in sorted(files):
            name = path.relative_to(tree).as_posix()
            require(path.resolve(strict=True) == path and path.is_file() and
                    not name.endswith((".map", ".pyc")), "unexpected production file")
            entry = tarfile.TarInfo(name)
            entry.mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
            entry.size = path.stat().st_size
            with path.open("rb") as stream:
                output.addfile(entry, stream)
    with archive.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(commit, *, release=False):
    OUTPUT.mkdir(exist_ok=True, parents=True, mode=0o700)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=OUTPUT) as tmp:
        tree = Path(tmp)
        print("Exporting committed runtime and frontend", file=sys.stderr)
        with tempfile.TemporaryFile() as snapshot:
            subprocess.run(["git", "--no-replace-objects", "archive", commit, "--", *RUNTIME, "frontend"],
                           cwd=ROOT, env=ENV, stdout=snapshot, stderr=subprocess.PIPE, check=True)
            snapshot.seek(0)
            subprocess.run(["tar", "-xf", "-"], cwd=tree, env=ENV, stdin=snapshot,
                           stderr=subprocess.PIPE, check=True)
        web = tree / "frontend"
        env = {**ENV, "VITE_PIVOT_BUILD_ID": commit}
        print("Installing locked frontend dependencies", file=sys.stderr)
        run(["npm", "ci", "--no-audit", "--no-fund", "--prefer-offline"], cwd=web, env=env)
        if release:
            print("Running frontend tests", file=sys.stderr)
            run(["npm", "test"], cwd=web)
            print("Running backend tests", file=sys.stderr)
            run([sys.executable, "-m", "pytest"])
        print("Typechecking and compiling production frontend", file=sys.stderr)
        run(["npm", "run", "build"], cwd=web, env=env)
        archive = tree / "production.tar"
        digest = package(tree, archive)
        now = datetime.now(timezone.utc)
        meta = {"channel": "production", "version": "2.0." + now.strftime("%Y%m%d%H%M%S%f"),
                "build_id": commit, "commit_sha": commit, "artifact_sha256": digest,
                "created_at": now.isoformat()}
        dest = OUTPUT / meta["version"]
        dest.mkdir(mode=0o700)
        archive.rename(dest / archive.name)
        (dest / "production-release.json").write_text(json.dumps(meta, sort_keys=True) + "\n")
        (dest / "timing.json").write_text(json.dumps({"build_seconds": time.monotonic() - started,
                                                      "bytes": (dest / archive.name).stat().st_size}) + "\n")
        return dest, meta


def target(env=os.environ):
    keys = {"PIVOT_PRODUCTION_" + name for name in ("SSH", "ROOT", "URL", "SSH_PORT", "SSH_SOCKET")}
    profile = OUTPUT / "target.json"
    if not keys.intersection(env) and profile.exists():
        info = profile.lstat()
        require(profile.resolve() == profile and info.st_uid == os.geteuid() and not info.st_mode & 0o077
                and info.st_nlink == 1 and info.st_size <= 8192, "unsafe production target profile")
        env = json.loads(profile.read_bytes())
        require(isinstance(env, dict) and env.keys() <= keys and all(isinstance(v, str) for v in env.values()),
                "invalid production target profile")

    def setting(name):
        key = "PIVOT_PRODUCTION_" + name
        require(env.get(key), f"missing {key}")
        return env[key]

    host, root, url = setting("SSH"), setting("ROOT"), setting("URL")
    parsed = urlsplit(url)
    require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", host), "invalid SSH target")
    require(Path(root).is_absolute() and ".." not in Path(root).parts and root != "/", "invalid production root")
    require(parsed.scheme == "https" and parsed.hostname and parsed.username is None and
            parsed.path == "/pivot2/" and not parsed.query and not parsed.fragment, "invalid production URL")
    ssh = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=12"]
    if port := env.get("PIVOT_PRODUCTION_SSH_PORT"):
        require(port.isdigit() and 0 < int(port) < 65536, "invalid SSH port")
        ssh += ["-p", port]
    if socket := env.get("PIVOT_PRODUCTION_SSH_SOCKET"):
        require(Path(socket).is_socket(), "approved SSH connection unavailable")
        ssh += ["-S", socket, "-o", "ProxyCommand=false"]
    return [*ssh, host], root, url


# Bootstrap only the committed controller over authenticated SSH, never execute code from the tar.
BOOTSTRAP = """import hashlib,sys
n,checksum = int(sys.argv[1]),sys.argv[2]
code = sys.stdin.buffer.read(n)
if hashlib.sha256(code).hexdigest() != checksum:
    raise SystemExit(2)
ns = {'__name__':'bootstrap'}
exec(compile(code, 'production.py', 'exec'), ns)
ns['receive'](code)
"""


def remote(connection, commit, action, meta=None, archive=None):
    ssh, root, url = connection
    code = git("show", f"{commit}:{SERVICE}")
    request = json.dumps({"url": url, "action": action, "meta": meta}, separators=(",", ":"))
    command = shlex.join([".venv/bin/python", "-I", "-c", BOOTSTRAP, str(len(code)),
                          hashlib.sha256(code).hexdigest(), request])
    raw = run([*ssh, "cd " + shlex.quote(root) + " && " + command],
              data=code + (archive.read_bytes() if archive else b""), env=None, timeout=600)
    result = json.loads(raw)
    require(result["ok"] is True, "remote " + action + " failed at " + result.get("stage", "unknown"))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "release"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="read-only production preflight")
    mode.add_argument("--recover", action="store_true", help="resume interrupted recovery without rebuilding")
    mode.add_argument("--drill", action="store_true", help="rehearse rollback and verify the old slot before installing the same build")
    options = parser.parse_args()
    if options.action == "build":
        require(not (options.check or options.drill or options.recover), "release options require release")
        commit = git("rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        dest, meta = build(commit)
        return {**meta, "archive": str((dest / "production.tar").relative_to(ROOT))}
    connection = target()
    if options.check or options.recover:
        commit = git("rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        return remote(connection, commit, "check" if options.check else "recover")
    commit = checkout()
    previous = remote(connection, commit, "check")
    dest, meta = build(commit, release=True)
    require(commit == checkout(), "HEAD changed during release")
    started = time.monotonic()
    result = remote(connection, commit, "drill" if options.drill else "install",
                    {"release": meta, "previous": previous["current"]}, dest / "production.tar")
    result["publish_seconds"] = time.monotonic() - started
    (dest / "receipt.json").write_text(json.dumps(result, sort_keys=True) + "\n")
    require(result["current"] == meta, "wrong live identity")
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(main(), indent=2))
    except Exception as error:
        message = str(error) if type(error) is RuntimeError else type(error).__name__
        print(f"Production command stopped: {message}", file=sys.stderr)
        sys.exit(2)
