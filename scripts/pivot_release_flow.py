"""Read-only diagnostics for previous GitHub releases. Use ./pivot release for production."""
import argparse
import base64
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import selectors
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlsplit
import zipfile


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from install import pivot as installer
from scripts import pivot_github_native_release as native


REPOSITORY = "Frankly666/pivot-agent-console"
REPOSITORY_ID = 1487027785
WORKFLOW = ".github/workflows/tag-candidate.yml"
TEMPLATE = "packaging/release/workflows/tag-candidate.yml"
INDEX = "pivot-release.json"
BUNDLE = "pivot-release.jsonl"
SCHEMA = "pivot-release-flow-v2"
TASKS = ("fresh_install", "same_origin_update", "bad_candidate_isolation")
PREFLIGHT_CHECKS = (
    "repository_identity", "main_release_line", "previous_release_proof",
    "tag_and_release_available", "workflow_and_lock_pins", "tag_protection", "isolated_host")
REMOTE_TASKS = {
    "fresh_install": "fresh",
    "same_origin_update": "update",
    "bad_candidate_isolation": "bad",
}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})\.(?:0|[1-9][0-9]{0,8})\.(?:0|[1-9][0-9]{0,8})")
SOURCE_LIMIT = 1040 * 1024 * 1024
ACCEPTANCE_ZIP_LIMIT = SOURCE_LIMIT + 512 * 1024 * 1024 + 32 * 1024 * 1024
MIB = 1024 * 1024
ACCEPTANCE_CODE_LIMIT = 512 * MIB
ACCEPTANCE_MEMBER_LIMIT = 100_000
ACCEPTANCE_UNPACK_LIMIT = ACCEPTANCE_CODE_LIMIT + 2 * SOURCE_LIMIT + 16 * MIB
ACCEPTANCE_BASE = "/var/lib/pivot2-acceptance"
CANDIDATE_NORMAL = "normal"
CANDIDATE_COLD = "foundation-only"
CANDIDATE_UPDATE_BASELINE = "update-baseline"
FOUNDATION_ONLY_DECLARATION = "packaging/release/foundation-only"
UPDATE_BASELINE_DECLARATION = "packaging/release/update-baseline"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def required_tasks(kind):
    require(kind in {CANDIDATE_NORMAL, CANDIDATE_COLD, CANDIDATE_UPDATE_BASELINE},
            "candidate kind is invalid")
    return TASKS if kind == CANDIDATE_NORMAL else TASKS[:1]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(MIB):
            value.update(chunk)
    return value.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_bytes())


def save_json(path, document):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name("." + path.name + "." + secrets.token_hex(4))
    with temporary.open("xb") as stream:
        stream.write(json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8") + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o600)
    os.replace(temporary, path)


def run(argv, *, cwd=None, env=None, timeout=1800, input_data=None, binary=False):
    result = subprocess.run(
        [str(item) for item in argv], cwd=cwd, env=env, input=input_data,
        stdin=None if input_data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
    )
    if result.returncode:
        diagnostic = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(diagnostic[-600:] if diagnostic else f"{Path(str(argv[0])).name} failed")
    return result.stdout if binary else result.stdout.decode("utf-8", "replace")


def github_token(gh):
    existing = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if existing:
        return existing
    token = run([gh, "auth", "token", "--hostname", "github.com"], timeout=30).strip()
    require(token and "\n" not in token, "trusted GitHub CLI is not authenticated")
    return token


def github_env(gh):
    env = os.environ.copy()
    env["GH_TOKEN"] = github_token(gh)
    env["GH_HOST"] = "github.com"
    env["GH_PROMPT_DISABLED"] = "1"
    return env


def gh_api(gh, path, *, env, paginate=False, binary=False):
    argv = [gh, "api", path]
    if paginate:
        argv.extend(["--paginate", "--slurp"])
    output = run(argv, env=env, timeout=120, binary=binary)
    return output if binary else json.loads(output)


def github_profile(gh, env):
    repository = gh_api(gh, f"repos/{REPOSITORY}", env=env)
    require(repository.get("id") == REPOSITORY_ID and repository.get("full_name") == REPOSITORY
            and repository.get("visibility") == "public" and repository.get("archived") is False,
            "repository identity or visibility changed")
    workflow = gh_api(gh, f"repos/{REPOSITORY}/actions/workflows/tag-candidate.yml", env=env)
    require(workflow.get("path") == WORKFLOW and workflow.get("state") == "active",
            "the protected tag candidate workflow is not active")
    return repository


def github_releases(gh, env):
    pages = gh_api(gh, f"repos/{REPOSITORY}/releases?state=all&per_page=100", env=env, paginate=True)
    require(isinstance(pages, list) and pages and all(isinstance(page, list) for page in pages),
            "GitHub release history is incomplete")
    releases = [item for page in pages for item in page]
    return releases


def approved_git_origin(url):
    url = url.strip()
    if re.fullmatch(r"git@github\.com:Frankly666/pivot-agent-console(?:\.git)?", url):
        return True
    parsed = urlsplit(url)
    path = parsed.path.rstrip("/")
    if (path not in {"/Frankly666/pivot-agent-console", "/Frankly666/pivot-agent-console.git"}
            or parsed.hostname != "github.com" or parsed.query or parsed.fragment or parsed.password is not None):
        return False
    if parsed.scheme == "https":
        return parsed.username is None and parsed.port in {None, 443}
    if parsed.scheme == "ssh":
        return parsed.username == "git" and parsed.port in {None, 22}
    return False


def check_git_origin(repo):
    for mode in ([], ["--push"]):
        origin = run(["git", "-C", repo, "remote", "get-url", *mode, "origin"]).strip()
        require(approved_git_origin(origin),
                "origin fetch and push URLs must be the original Frankly666/pivot-agent-console repository")


def check_remote_availability(repo, version, commit, gh, env):
    tag = "v" + version
    listed = run(["git", "-C", repo, "ls-remote", "--tags", "origin", f"refs/tags/{tag}",
                  f"refs/tags/{tag}^{{}}"])
    require(not listed.strip(), f"tag {tag} already exists; protected tags are never reused")
    releases = github_releases(gh, env)
    require(not any(item.get("draft") is True for item in releases),
            "a draft Release already exists; another release may be in progress")
    require(not any(item.get("tag_name") == tag for item in releases),
            f"Release or draft {tag} already exists; never overwrite it")
    pages = gh_api(gh, f"repos/{REPOSITORY}/actions/workflows/tag-candidate.yml/runs?per_page=100",
                   env=env, paginate=True)
    require(isinstance(pages, list) and pages and all(
        isinstance(page, dict) and isinstance(page.get("workflow_runs"), list) for page in pages),
            "GitHub Actions run history is incomplete")
    active = [item for page in pages for item in page["workflow_runs"] if isinstance(item, dict)
              and item.get("status") in {"queued", "in_progress", "waiting", "requested", "pending"}]
    require(not active, "a tag candidate workflow run is already active; wait before reserving a tag")
    return tag


def v_tag_ruleset(item):
    conditions = item.get("conditions", {}).get("ref_name", {})
    include = conditions.get("include")
    exclude = conditions.get("exclude")
    return (item.get("target") == "tag" and item.get("enforcement") == "active"
            and isinstance(include, list) and isinstance(exclude, list) and not exclude
            and any(pattern in {"refs/tags/v*", "refs/tags/v**", "refs/tags/*", "refs/tags/**", "~ALL"}
                    for pattern in include))


def check_tag_protection(gh, env, owner_id):
    pages = gh_api(gh, f"repos/{REPOSITORY}/rulesets?includes_parents=true&per_page=100",
                   env=env, paginate=True)
    require(isinstance(pages, list) and pages and all(isinstance(page, list) for page in pages),
            "GitHub tag ruleset history is incomplete")
    listed = [item for page in pages for item in page]
    rules = []
    for item in listed:
        if not isinstance(item, dict) or item.get("target") != "tag" or item.get("enforcement") != "active":
            continue
        rule_id = item.get("id")
        require(type(rule_id) is int and rule_id > 0, "GitHub tag ruleset identity is invalid")
        detail = gh_api(gh, f"repos/{REPOSITORY}/rulesets/{rule_id}", env=env)
        require(isinstance(detail, dict) and detail.get("id") == rule_id,
                "GitHub tag ruleset changed while it was being checked")
        if not v_tag_ruleset(detail):
            continue
        rules.append(detail)
    created = [item for item in rules if any(
        rule.get("type") == "creation" for rule in item.get("rules", []) if isinstance(rule, dict))]
    require(created, "no active tag ruleset restricts creation of refs/tags/v*")

    def bypass(item):
        actors = item.get("bypass_actors")
        if not isinstance(actors, list):
            return None
        return [(actor.get("actor_id"), actor.get("actor_type"), actor.get("bypass_mode"))
                if isinstance(actor, dict) else None for actor in actors]

    require(all(bypass(item) == [(owner_id, "User", "always")] for item in created),
            "v* tag creation must be restricted to the repository owner only")
    immutable = [item for item in rules if {"update", "deletion"} & {
        rule.get("type") for rule in item.get("rules", []) if isinstance(rule, dict)}]
    kinds = {rule.get("type") for item in immutable for rule in item.get("rules", [])
             if isinstance(rule, dict) and rule.get("type") in {"update", "deletion"}}
    require(kinds == {"update", "deletion"}
            and all(bypass(item) == [] for item in immutable),
            "v* tags must reject updates and deletion without bypass actors")
    return {"creation": sorted(item["id"] for item in created),
            "immutable": sorted(item["id"] for item in immutable), "owner_id": owner_id}


def check_repository_controls(repo, commit, gh, env, owner_id):
    workflow = Path(repo) / WORKFLOW
    template = Path(repo) / TEMPLATE
    require(workflow.read_bytes() == template.read_bytes(), "active tag workflow differs from its reviewed template")
    variables = {}
    for name in ("PIVOT_CI_PYTHON_LOCK_SHA256", "PIVOT_RUNTIME_PYTHON_LOCK_SHA256",
                 "PIVOT_FRONTEND_LOCK_SHA256"):
        variables[name] = run([gh, "variable", "get", name, "--repo", REPOSITORY],
                              env=env, timeout=30).strip()
        require(DIGEST.fullmatch(variables[name]), f"repository variable {name} is missing or invalid")
    locks = (("PIVOT_CI_PYTHON_LOCK_SHA256", "packaging/release/python-linux-amd64.lock", "CI Python lock"),
             ("PIVOT_RUNTIME_PYTHON_LOCK_SHA256", "packaging/release/python-runtime-linux-amd64.lock",
              "runtime Python lock"),
             ("PIVOT_FRONTEND_LOCK_SHA256", "frontend/package-lock.json", "frontend lock"))
    for variable, path, label in locks:
        require(variables[variable] == file_digest(Path(repo) / path),
                label + " differs from its protected variable")
    run([sys.executable, "-I", "-B", Path(repo) / "packaging/release/check_main_acceptance.py",
         "--commit", commit], cwd=repo, env=env, timeout=120)
    tags = check_tag_protection(gh, env, owner_id)
    return variables, tags


def verify_previous(repo, version, commit, gh, env, directory):
    directory = Path(directory)
    latest = gh_api(gh, f"repos/{REPOSITORY}/releases/latest", env=env)
    tag = latest["tag_name"]
    require(tag.startswith("v") and native.version_order(tag[1:]) < native.version_order(version)
            and latest["immutable"] is True and latest["draft"] is False and latest["prerelease"] is False,
            "release version must advance the current immutable Latest")
    directory.mkdir(mode=0o700)
    run([gh, "release", "download", tag, "--repo", REPOSITORY, "--dir", directory,
         "--pattern", INDEX, "--pattern", BUNDLE], env=env)
    native.verify_previous(directory, tag[1:], Path(gh))
    native.preflight_kind(repo, commit, directory / INDEX)
    document = read_json(directory / INDEX)
    latest = gh_api(gh, f"repos/{REPOSITORY}/releases/latest", env=env)
    require(isinstance(latest, dict) and type(latest.get("id")) is int and latest["id"] > 0
            and document["commit"] != commit and latest.get("tag_name") == document["tag"] and latest.get("immutable") is True
            and latest.get("draft") is False and latest.get("prerelease") is False,
            "verified previous release is not the immutable Latest")
    return {
        "id": latest["id"], "tag": document["tag"], "commit": document["commit"], "tree": document["tree"],
        "index_sha256": file_digest(directory / INDEX),
        "bundle_sha256": file_digest(directory / BUNDLE),
        "sequence": document["sequence"],
    }


def ssh_argv(specification):
    argv = shlex.split(specification)
    require(argv and Path(argv[0]).name == "ssh", "test host must be an explicit SSH command")
    return argv


def remote(host, command, *, sudo, input_data=None, timeout=1800):
    prefix = ["sudo", "-n"] if sudo else []
    remote_command = shlex.join(prefix + command)
    return run(host + [remote_command], timeout=timeout, input_data=input_data)


def python_command(script, *arguments):
    return ["/bin/sh", "-c", PYTHON_BOOT, "pivot-acceptance-python", script, *arguments]


HOST_IDENTITY_CODE = r"""
import base64, hashlib, os, pathlib, platform, re, socket, stat, subprocess

def _tool(argv):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=10, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    except (OSError, subprocess.SubprocessError):
        return None

def _root_read(path, maximum):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                or info.st_nlink != 1 or not 0 < info.st_size <= maximum):
            raise OSError("untrusted root file")
        raw = os.read(fd, maximum + 1)
        if len(raw) != info.st_size:
            raise OSError("incomplete root file")
        return raw
    finally:
        os.close(fd)

def host_identity():
    problems = []
    kernel, arch = platform.release(), platform.machine()
    if platform.system() != "Linux" or arch != "x86_64" or not kernel:
        problems.append("not Linux x86_64")
    glibc = ""
    result = _tool(["/usr/bin/getconf", "GNU_LIBC_VERSION"])
    parts = result.stdout.decode("ascii", "replace").split() if result and result.returncode == 0 else []
    if len(parts) == 2 and parts[0] == "glibc":
        glibc = parts[1]
    version = r"[0-9]+(?:\.[0-9]+)+"
    if not re.fullmatch(version, glibc):
        fallback = platform.libc_ver()[1]
        glibc = fallback if re.fullmatch(version, fallback) else ""
    if not glibc:
        problems.append("glibc version is unavailable")
    try:
        pid1 = pathlib.Path("/proc/1/comm").read_text().strip()
    except OSError:
        pid1 = ""
    result = _tool(["/usr/bin/systemctl", "--version"])
    lines = result.stdout.decode("ascii", "replace").splitlines() if result and result.returncode == 0 else []
    match = re.match(r"systemd ([0-9]+(?:\.[0-9]+)?)", lines[0]) if lines else None
    systemd = match.group(1) if match else ""
    if pid1 != "systemd" or not pathlib.Path("/run/systemd/system").is_dir() or not systemd:
        problems.append("PID 1 is not systemd")
    instance = None
    try:
        machine = _root_read("/etc/machine-id", 256).strip()
        key = _root_read("/etc/ssh/ssh_host_ed25519_key.pub", 16384).strip()
        fields = key.split()
        blob = (base64.b64decode(fields[1], validate=True)
                if len(fields) in (2, 3) and fields[0] == b"ssh-ed25519" else b"")
        if (not 16 <= len(machine) <= 128 or not re.fullmatch(rb"[0-9a-fA-F-]+", machine)
                or not any(value not in b"0-" for value in machine)
                or len(blob) < 51 or b"ssh-ed25519" not in blob):
            raise OSError("invalid root host identity")
        instance = hashlib.sha256(b"pivot2-acceptance-host-v1\n" + machine + b"\n" + key + b"\n").hexdigest()
    except (OSError, ValueError, TypeError):
        problems.append("root host identity is unavailable")
    return {"problems": problems, "kernel": kernel, "arch": arch, "glibc": glibc,
            "pid1": pid1, "systemd": systemd, "instance": instance}

def identity_facts(identity):
    return {"os": "Linux", **{k: identity[k] for k in ("arch", "kernel", "glibc", "pid1", "systemd")}}

def isolated_marker_problem():
    marker = pathlib.Path("/etc/pivot2-acceptance/isolated")
    try:
        info, parent = marker.lstat(), marker.parent.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
                or info.st_nlink != 1 or marker.read_bytes() != b"pivot2-isolated-acceptance-v1\n"
                or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022):
            return "isolated acceptance marker is invalid"
    except OSError:
        return "isolated acceptance marker is absent"
    return None

def fresh_host_problems():
    problems = []
    for port in (18080, 18771, 18772, 18773, 18774):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", port))
        except OSError:
            problems.append("occupied acceptance loopback port: " + str(port))
    occupied = (
        "/etc/systemd/system/pivot2-v1.service", "/etc/systemd/system/pivot2-v1-updater.service",
        "/etc/pivot2-v1", "/var/lib/pivot2-v1-updater", "/var/lib/pivot2-v1-updater-private",
        "/opt/pivot2-v1-updater", "/usr/local/libexec/pivot2-v1",
        "/var/lib/pivot2-acceptance-ingress-code", "/var/lib/pivot2-acceptance-updater-code")
    problems.extend("existing Pivot path: " + path for path in occupied if os.path.lexists(path))
    base = pathlib.Path("/var/lib/pivot2-acceptance")
    try:
        if os.path.lexists(base):
            info = base.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                problems.append("existing acceptance work path is not trusted")
            elif any(base.iterdir()):
                problems.append("existing acceptance work directory is not empty")
    except OSError:
        problems.append("cannot inspect acceptance work directory")
    return problems
"""

PYTHON_BOOT = r"""
script=$1
shift
for python in /usr/bin/python3.12 /usr/bin/python3.11 /usr/bin/python3; do
    [ -x "$python" ] || continue
    "$python" -I -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1 || continue
    exec "$python" -I -B -c "$script" "$@"
done
printf '%s\n' 'isolated host has no Python 3.11 or newer interpreter' >&2
exit 1
"""

HOST_PROBE = r"""
import json, os, sys
""" + HOST_IDENTITY_CODE + r"""
arguments = sys.argv[1:]
mode = arguments[0] if arguments else "identity"
expected = arguments[1] if len(arguments) > 1 else ""
if sys.version_info < (3, 11):
    raise SystemExit("acceptance Python is older than 3.11")
identity = host_identity()
problems = list(identity["problems"])
marker = isolated_marker_problem()
problems.extend([marker] if marker else [])
if os.geteuid() != 0:
    problems.append("host probe must run as root")
if expected and identity["instance"] != expected:
    problems.append("host identity differs from the approved instance")
if mode == "fresh":
    problems.extend(fresh_host_problems())
if mode == "reset":
    if len(arguments) != 3 or not re.fullmatch(r"[0-9a-f]{64}", expected) or not arguments[2].strip():
        problems.append("isolated reset needs an approved identity and command")
    if problems:
        print(json.dumps({"ok": False, "problems": problems}, sort_keys=True))
        raise SystemExit(2)
    raise SystemExit(subprocess.run(["/bin/sh", "-c", arguments[2]]).returncode)
facts = dict(identity_facts(identity), instance=identity["instance"])
print(json.dumps({"ok": not problems, "problems": problems, "uid": os.geteuid(),
                  "pid1": identity["pid1"], "machine": identity["arch"],
                  "instance": identity["instance"], "host_facts": facts}, sort_keys=True))
"""

REMOTE_RECEIVER_CODE = r"""
import base64, hashlib, json, os, pathlib, re, shutil, stat, subprocess, sys, tarfile, tempfile
""" + HOST_IDENTITY_CODE + r"""
MIB = 1024 * 1024

def remove_private(paths):
    for path in paths:
        if path is None:
            continue
        item = pathlib.Path(path)
        if not os.path.lexists(item):
            continue
        try:
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink()
        except OSError as error:
            raise RuntimeError("private cleanup failed: " + str(error)) from None
        if os.path.lexists(item):
            raise RuntimeError("private cleanup incomplete")

def cleanup_rejection(paths, error):
    try:
        remove_private(paths)
    except Exception as cleanup:
        return {"state": "unknown", "error": "rejected payload cleanup failed: " + str(cleanup)[:300]}
    return {"state": "rejected", "error": str(error)[:500]}

def unpack_archive(archive, destination, member_limit, byte_limit):
    seen, count, total = set(), 0, 0
    with tarfile.open(archive, "r:") as package:
        for member in package:
            count += 1
            if count > member_limit: raise RuntimeError("acceptance archive has too many members")
            name = member.name[:-1] if member.isdir() and member.name.endswith("/") else member.name
            parts = name.split("/")
            if (not name or name.startswith("/") or "\\" in name or "\x00" in name
                    or any(part in {"", ".", ".."} for part in parts) or name in seen):
                raise RuntimeError("acceptance archive has an unsafe or duplicate path")
            if member.linkname or not (member.isdir() or member.isfile()):
                raise RuntimeError("acceptance archive contains an unsupported entry")
            if member.size < 0 or member.size > byte_limit: raise RuntimeError("acceptance archive member is oversized")
            total += member.size
            if total > byte_limit: raise RuntimeError("acceptance archive is oversized")
            target = destination.joinpath(*parts)
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            if member.isdir():
                target.mkdir(mode=0o755, exist_ok=True)
            else:
                with package.extractfile(member) as incoming, target.open("xb") as outgoing:
                    copied = 0
                    while chunk := incoming.read(MIB):
                        copied += len(chunk)
                        outgoing.write(chunk)
                        if copied > member.size:
                            break
                if copied != member.size: raise RuntimeError("acceptance archive member was not complete")
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
            seen.add(name)
    if count == 0: raise RuntimeError("acceptance archive is empty")

def receive_and_execute(config, source, identity):
    base = pathlib.Path(config["base_dir"])
    final_root = pathlib.Path(config["final_root"])
    upload = staging = None
    try:
        numeric = ("payload_size", "member_limit", "byte_limit", "runner_timeout")
        if (any(type(config.get(key)) is not int or config[key] <= 0 for key in numeric)
                or config["runner_timeout"] > 7200
                or not re.fullmatch(r"[0-9a-f]{64}", str(config.get("payload_sha256", "")))
                or config["payload_size"] > config["byte_limit"]):
            return {"state": "rejected", "error": "invalid acceptance receiver configuration"}
        if final_root.parent != base or not final_root.name.startswith("run-"):
            raise RuntimeError("invalid acceptance run directory")
        if not os.path.lexists(base):
            base.mkdir(mode=0o700, parents=True)
        if (not base.is_dir() or base.is_symlink() or base.lstat().st_uid != os.geteuid()
                or base.lstat().st_mode & 0o022 or any(base.iterdir())):
            raise RuntimeError("acceptance work directory is not private or empty")
        base.chmod(0o700)
        fd, name = tempfile.mkstemp(prefix=".upload-", dir=base)
        upload = pathlib.Path(name)
        os.fchmod(fd, 0o600)
        expected_size, expected_sha = config["payload_size"], config["payload_sha256"]
        received, hasher = 0, hashlib.sha256()
        with os.fdopen(fd, "wb") as output:
            while received < expected_size and (chunk := source.read(min(MIB, expected_size - received))):
                received += len(chunk)
                hasher.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        extra = source.read(1)
        if received != expected_size or extra:
            return cleanup_rejection([upload], "acceptance payload length mismatch")
        if hasher.hexdigest() != expected_sha:
            return cleanup_rejection([upload], "acceptance payload digest mismatch")
        staging = pathlib.Path(tempfile.mkdtemp(prefix=".staging-", dir=base))
        if os.geteuid() == 0:
            os.chown(staging, 0, 0)
        os.chmod(staging, 0o700)
        try:
            unpack_archive(upload, staging, config["member_limit"], config["byte_limit"])
            for name in ("request.json", "install/pivot.py", "packaging/acceptance/isolated_runner.py"):
                info = (staging / name).lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise RuntimeError("acceptance payload is missing a required regular file")
        except Exception as error:
            return cleanup_rejection([staging, upload], error)
        try:
            remove_private([upload])
        except Exception as error:
            detail = str(error)[:300]
            try:
                remove_private([staging])
            except Exception as cleanup:
                detail = (detail + "; staging cleanup failed: " + str(cleanup))[:300]
            return {"state": "unknown", "error": "upload cleanup failed: " + detail}
        upload = None
        if os.path.lexists(final_root):
            return cleanup_rejection([staging], "final acceptance directory already exists")
        try:
            os.rename(staging, final_root)
        except OSError as error:
            return cleanup_rejection([staging], "atomic promotion failed: " + str(error))
        staging = None
        runner, request = final_root / "packaging/acceptance/isolated_runner.py", final_root / "request.json"
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
               "PIVOT_ACCEPTANCE_RUN_ID": str(config["run_id"])}
        runner_request = request
        try:
            request_document = json.loads(request.read_bytes())
            if isinstance(request_document, dict) and request_document.get("kind") == "update-baseline":
                normalized = dict(request_document, kind="normal")
                fd, name = tempfile.mkstemp(prefix=".runner-request-", dir=final_root)
                with os.fdopen(fd, "wb") as output:
                    output.write(json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("ascii"))
                os.chmod(name, 0o600)
                runner_request = pathlib.Path(name)
            try:
                result = subprocess.run([sys.executable, "-I", "-B", str(runner),
                                         "--request", str(runner_request)], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        timeout=config["runner_timeout"], env=env)
            finally:
                if runner_request != request:
                    runner_request.unlink(missing_ok=True)
        except Exception as error:
            return {"state": "unknown", "error": "isolated runner did not finish: " + str(error)[:300]}
        lines = [line for line in result.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
        try:
            payload = json.loads(lines[-1]) if lines else None
        except ValueError:
            payload = None
        if (not isinstance(payload, dict) or payload.get("status") not in {"passed", "failed"}
                or result.returncode not in (0, 1)
                or (result.returncode == 0) != (payload.get("status") == "passed")):
            return {"state": "unknown", "error": "isolated runner returned an unreadable result"}
        facts = payload.get("host_facts")
        if facts is not None:
            expected = identity_facts(identity)
            if not isinstance(facts, dict) or any(facts.get(k) != v for k, v in expected.items()):
                return {"state": "unknown", "error": "isolated runner host facts differ from receiver host"}
            payload["host_facts"] = dict(facts, instance=identity["instance"])
        elif payload["status"] == "passed":
            return {"state": "unknown", "error": "isolated runner passed without host facts"}
        return {"state": "completed", "result": payload}
    except Exception as error:
        return {"state": "unknown", "error": str(error)[:500]}
"""

REMOTE_RECEIVER_MAIN = r"""
def main():
    config = json.loads(base64.b64decode(sys.argv[1], validate=True).decode("ascii"))
    if not isinstance(config, dict): raise SystemExit("invalid acceptance receiver configuration")
    base = pathlib.Path(config.get("base_dir", ""))
    final_root = pathlib.Path(config.get("final_root", ""))
    task, run_id = config.get("task"), config.get("run_id")
    if (config.get("base_dir") != "/var/lib/pivot2-acceptance"
            or task not in {"fresh", "update", "bad"} or type(run_id) is not int or run_id <= 0
            or final_root != base / ("run-" + str(run_id) + "-1-" + task)):
        raise SystemExit("invalid acceptance receiver destinations")
    os.umask(0o077)
    identity = host_identity()
    problems = [] if os.geteuid() == 0 else ["acceptance receiver must run as root"]
    problems.extend(identity["problems"])
    marker = isolated_marker_problem()
    problems += [marker] if marker else []
    if not config.get("host_instance") or identity["instance"] != config["host_instance"]:
        problems.append("host identity differs from the approved instance")
    problems.extend(fresh_host_problems())
    if os.path.lexists(final_root): problems.append("acceptance run directory already exists")
    if problems:
        print(json.dumps({"state": "refused", "error": "; ".join(problems[:8])}, sort_keys=True,
                         separators=(",", ":")), flush=True)
        raise SystemExit(2)
    print(json.dumps({"state": "ready", "instance": identity["instance"]}, sort_keys=True,
                     separators=(",", ":")), flush=True)
    response = receive_and_execute(config, sys.stdin.buffer, identity)
    print(json.dumps(response, sort_keys=True, separators=(",", ":")), flush=True)
    raise SystemExit(0 if response["state"] in {"completed", "rejected"} else 1)

if __name__ == "__main__":
    main()
"""


def valid_host_facts(facts, instance):
    return (isinstance(facts, dict) and facts.get("os") == "Linux" and facts.get("arch") == "x86_64"
            and isinstance(facts.get("kernel"), str) and 0 < len(facts["kernel"]) <= 256
            and isinstance(facts.get("glibc"), str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", facts["glibc"])
            and facts.get("pid1") == "systemd" and isinstance(facts.get("systemd"), str)
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,3}", facts["systemd"]) and facts.get("instance") == instance)


def require_host_facts(facts, instance):
    require(valid_host_facts(facts, instance),
            "host receipt does not prove Linux, glibc, systemd and the approved instance")


def probe_host(host, sudo, *, expected_instance=None, require_fresh=False):
    arguments = ["fresh" if require_fresh else "identity"] + ([expected_instance] if expected_instance is not None else [])
    output = remote(host, python_command(HOST_PROBE, *arguments),
                    sudo=sudo, timeout=60).strip()
    try:
        report = json.loads(output.splitlines()[-1])
    except (IndexError, ValueError):
        raise RuntimeError("test host probe returned an invalid report") from None
    require(isinstance(report, dict) and report.get("ok") is True,
            "; ".join(report.get("problems") or ["test host preflight failed"]))
    require(report.get("uid") == 0, "test host probe must run as root; use --remote-sudo when needed")
    require(DIGEST.fullmatch(str(report.get("instance", ""))),
            "test host probe did not return a protected host identity")
    require_host_facts(report.get("host_facts"), report["instance"])
    if expected_instance is not None:
        require(report["instance"] == expected_instance,
                "test host identity differs from the approved preflight host")
    return report


def reset_host(host, sudo, expected_instance, reset_command):
    require(DIGEST.fullmatch(str(expected_instance)) and isinstance(reset_command, str) and reset_command.strip(),
            "isolated reset needs the approved host identity and an explicit command")
    remote(host, python_command(HOST_PROBE, "reset", expected_instance, reset_command),
           sudo=sudo, timeout=900)


def preflight(args):
    require(VERSION.fullmatch(args.version), "release version must have three numeric components")
    repo = Path(args.repo).resolve()
    require(repo.is_dir(), "checkout is missing")
    check_git_origin(repo)
    run(["git", "-C", repo, "fetch", "origin", "main"], timeout=120)
    head = run(["git", "-C", repo, "rev-parse", "HEAD"]).strip()
    remote_main = run(["git", "-C", repo, "rev-parse", "origin/main"]).strip()
    commit = args.commit or remote_main
    require(SHA.fullmatch(commit) and commit == remote_main, "release commit must be the current remote main")
    require(head == commit, "checkout HEAD must be the exact release commit")
    require(not run(["git", "-C", repo, "status", "--porcelain"]).strip(),
            "checkout must be clean before preflight")
    kind = candidate_declaration(repo, commit)
    require(kind == CANDIDATE_NORMAL or args.test_host,
            "foundation-only and update-baseline candidates require an explicit --test-host")
    state_path, bound, recorded_host = Path(args.state), None, None
    if state_path.exists():
        existing = read_json(state_path)
        require(isinstance(existing, dict), "release flow state is invalid; use a new state file")
        recorded = existing.get("preflight")
        require(isinstance(recorded, dict) and existing.get("candidate") is None
                and recorded.get("version") == args.version and recorded.get("commit") == commit,
                "state already contains another release or candidate evidence; use a new state file")
        recorded_host = recorded.get("host")
        require(recorded_host is None or isinstance(recorded_host, dict),
                "preflight host binding is invalid; use a new state file")
        if isinstance(recorded_host, dict) and recorded_host.get("instance") is not None:
            bound = approved_host_instance(existing)
            require(args.test_host, "existing preflight is bound to an isolated host; pass the same --test-host")
    tree = run(["git", "-C", repo, "rev-parse", commit + "^{tree}"]).strip()
    require(SHA.fullmatch(tree), "cannot resolve the release tree")
    gh, env = args.gh, github_env(args.gh)
    repository = github_profile(gh, env)
    owner = repository.get("owner")
    require(isinstance(owner, dict) and type(owner.get("id")) is int and owner["id"] > 0,
            "repository owner identity is missing")
    controls, tag_rules = check_repository_controls(repo, commit, gh, env, owner["id"])
    tag = check_remote_availability(repo, args.version, commit, gh, env)
    with tempfile.TemporaryDirectory(prefix="pivot-previous-") as temporary:
        previous = verify_previous(repo, args.version, commit, gh, env, Path(temporary).resolve() / "previous")
    host = None
    if args.test_host:
        probed = probe_host(ssh_argv(args.test_host), args.remote_sudo, expected_instance=bound, require_fresh=True)
        if recorded_host is not None:
            require(probed["instance"] == recorded_host["instance"],
                    "test host identity differs from the approved preflight host")
            host = recorded_host
        else:
            host = probed
    checks = {name: "passed" for name in PREFLIGHT_CHECKS[:-1]}
    if host is not None:
        checks["isolated_host"] = "passed"
    elif kind == CANDIDATE_NORMAL:
        checks["isolated_host"] = "not_required"
    else:
        raise RuntimeError("high-risk candidate requires a probed isolated host")
    record = {
        "recorded_at": now(), "commit": commit, "tree": tree, "version": args.version,
        "candidate_kind": kind,
        "tag": tag, "previous": previous, "lock_variables": controls, "tag_rules": tag_rules,
        "checks": checks, "host": host,
    }
    state = {"schema": SCHEMA, "preflight": record, "candidate": None}
    save_json(args.state, state)
    if getattr(args, "command", None) != "release":
        print(json.dumps(state, sort_keys=True, indent=2, ensure_ascii=False))
    return state


def validate_preflight(state, version, commit):
    require(isinstance(state, dict) and state.get("schema") == SCHEMA, "release flow state schema is invalid")
    record = state.get("preflight")
    checks = record.get("checks") if isinstance(record, dict) else None
    require(isinstance(record, dict) and isinstance(checks, dict)
            and record.get("version") == version and record.get("commit") == commit
            and record.get("tag") == "v" + version and SHA.fullmatch(str(record.get("tree", "")))
            and all(checks.get(name) == "passed" for name in PREFLIGHT_CHECKS),
            "run a fresh successful preflight for this exact commit and version")
    approved_host_instance(state)
    require(valid_previous(record.get("previous")),
            "preflight previous release identity is incomplete; use a new state file")
    return state


def valid_previous(previous):
    return (isinstance(previous, dict) and type(previous.get("id")) is int and previous["id"] > 0
            and isinstance(previous.get("tag"), str) and SHA.fullmatch(str(previous.get("commit", "")))
            and SHA.fullmatch(str(previous.get("tree", "")))
            and DIGEST.fullmatch(str(previous.get("index_sha256", "")))
            and DIGEST.fullmatch(str(previous.get("bundle_sha256", ""))))


def approved_host_instance(state):
    host = (state.get("preflight") or {}).get("host") if isinstance(state, dict) else None
    require(isinstance(host, dict) and DIGEST.fullmatch(str(host.get("instance", ""))),
            "preflight has no approved isolated host identity; use a new state file")
    return host["instance"]


def require_checkout(repo, commit):
    head = run(["git", "-C", repo, "rev-parse", "HEAD"]).strip()
    require(head == commit, "release flow must run from a checkout at the exact candidate commit")
    require(not run(["git", "-C", repo, "status", "--porcelain"]).strip(),
            "release flow checkout must be clean")
    tree = run(["git", "-C", repo, "rev-parse", commit + "^{tree}"]).strip()
    require(SHA.fullmatch(tree), "cannot resolve the candidate tree")
    return tree


def tag_command(args):
    if Path(args.state).exists():
        existing = read_json(args.state)
        recorded = existing.get("preflight") if isinstance(existing, dict) else None
        host = recorded.get("host") if isinstance(recorded, dict) else None
        require(host is None or isinstance(host, dict), "preflight host binding is invalid; use a new state file")
        if isinstance(host, dict) and host.get("instance") is not None:
            require(args.test_host, "tagging must recheck the approved isolated host")
            probe_host(ssh_argv(args.test_host), args.remote_sudo,
                       expected_instance=approved_host_instance(existing))
    state = preflight(args)
    record = state["preflight"]
    kind = record.get("candidate_kind")
    require(kind in {CANDIDATE_NORMAL, CANDIDATE_COLD, CANDIDATE_UPDATE_BASELINE},
            "preflight did not record a valid candidate kind; use a new state file")
    isolated = record["checks"].get("isolated_host")
    if kind == CANDIDATE_NORMAL and isolated == "not_required":
        require(record.get("host") is None,
                "normal preflight without an isolated host must not retain a host binding")
    else:
        require(isolated == "passed",
                "tagging requires a successful read-only preflight of the isolated systemd host")
        approved_host_instance(state)
    tag = record["tag"]
    commands = [["git", "-C", args.repo, "tag", "-a", tag, args.commit, "-m", native.tag_message(tag, record["previous"])],
                ["git", "-C", args.repo, "push", "origin", f"refs/tags/{tag}"]]
    if not args.execute:
        print(json.dumps({"dry_run": True, "commands": commands}, ensure_ascii=False))
        return
    require(args.confirm_tag == tag, "--confirm-tag must exactly match the fresh preflight tag")
    run(commands[0], timeout=60)
    try:
        run(commands[1], timeout=120)
    except Exception as error:
        raise RuntimeError(f"tag push failed after creating local {tag}; inspect before any retry: {error}") from None
    state = read_json(args.state)
    state["preflight"]["tagged_at"] = now()
    save_json(args.state, state)
    print(f"Pushed {tag} at {args.commit}. Waiting for the protected workflow.", flush=True)


def download_artifact(gh, env, artifact_id, target):
    target = Path(target)
    argv = [gh, "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip"]
    # Large batches can progress for longer than the former whole-file deadline.
    # Abort stalled transfers and cap the saved bytes, without printing signed CDN URLs.
    try:
        with target.open("xb") as output, subprocess.Popen(
                argv, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL) as transfer:
            previous = 0
            try:
                while True:
                    try:
                        code = transfer.wait(timeout=90)
                        require(code == 0, f"GitHub artifact {artifact_id} download failed")
                        break
                    except subprocess.TimeoutExpired:
                        size = output.tell()
                        require(previous < size <= ACCEPTANCE_ZIP_LIMIT,
                                f"GitHub artifact {artifact_id} stalled or exceeded size limit")
                        previous = size
            finally:
                if transfer.poll() is None:
                    transfer.kill()
    except FileExistsError:
        raise
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    require(0 < target.stat().st_size <= ACCEPTANCE_ZIP_LIMIT,
            "artifact zip exceeds the bounded acceptance size")


def extract_artifact(zip_path, target):
    target.mkdir(parents=True, exist_ok=True)
    seen = set()
    total = 0
    with zipfile.ZipFile(zip_path) as archive:
        require(len(archive.infolist()) <= 16, "artifact zip has too many entries")
        for item in archive.infolist():
            name = item.filename
            if name.endswith("/"):
                require(name.rstrip("/") not in {"", ".", ".."} and "/" not in name.rstrip("/"),
                        "artifact zip has an unsafe directory")
                continue
            require("/" not in name and Path(name).name == name and name not in seen,
                    "artifact zip has an unsafe or duplicate filename")
            mode = (item.external_attr >> 16) & 0o170000
            require(mode in (0, stat.S_IFREG), "artifact zip contains a non-regular file")
            total += item.file_size
            require(item.file_size <= SOURCE_LIMIT and total <= ACCEPTANCE_ZIP_LIMIT,
                    "artifact zip exceeds the bounded acceptance size")
            with archive.open(item) as source, (target / name).open("xb") as output:
                while chunk := source.read(MIB):
                    output.write(chunk)
            seen.add(name)
    return seen


def candidate_run(gh, env, version, commit, run_id):
    def metadata(path):
        require(isinstance(path, str) and path.startswith("/"), "invalid candidate metadata route")
        return gh_api(gh, f"repos/{REPOSITORY}{path}", env=env)
    run_info = installer.current_candidate_run(metadata, run_id, "v" + version, commit, listing=metadata)
    require(type(run_info.get("run_number")) is int and run_info["run_number"] > 0,
            "the approved Actions run has no build number")
    return run_info


def fetch_run_bundle(gh, env, version, commit, run_id, directory):
    run_info = candidate_run(gh, env, version, commit, run_id)
    attempt, run_number = run_info["run_attempt"], run_info["run_number"]
    artifacts = gh_api(gh, f"repos/{REPOSITORY}/actions/runs/{run_id}/artifacts?per_page=100", env=env)
    items = artifacts.get("artifacts")
    require(isinstance(items, list) and artifacts.get("total_count") == len(items) == 3,
            "the selected run must expose exactly three artifacts")
    selected = []
    for prefix in ("pivot-payloads-", "pivot-index-", "pivot-proof-"):
        match = [item for item in items if item.get("name", "").startswith(prefix)]
        require(len(match) == 1 and match[0].get("name") == prefix + f"{run_id}-{attempt}"
                and match[0].get("expired") is False, "the selected run has a foreign or expired artifact")
        selected.append(match[0])
    require(len({item["id"] for item in selected}) == 3, "duplicate Actions artifact identity")
    directory, files = Path(directory), set()
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    for item in selected:
        archive = directory / f".{item['id']}.zip"
        download_artifact(gh, env, item["id"], archive)
        require(item.get("digest") == "sha256:" + file_digest(archive),
                "downloaded artifact differs from the selected Actions run")
        files |= extract_artifact(archive, directory)
        archive.unlink()
    source = f"pivot-{version}-linux-amd64-source.tar"
    tar_files = {name for name in files if name.endswith(".tar")}
    require(INDEX in files and BUNDLE in files and source in tar_files
            and len(tar_files) in (1, 2) and len(files) == 2 + len(tar_files)
            and all(DIGEST.fullmatch(name[:-4]) for name in tar_files - {source}),
            "the three run artifacts do not form a reviewed candidate asset set")
    return {"id": run_id, "attempt": attempt, "run_number": run_number, "html_url": run_info.get("html_url"),
            "artifacts": {item["name"]: item["id"] for item in selected}}


def verify_candidate_bundle(repo, version, directory, gh, env, run_id):
    script = Path(repo) / "scripts/pivot_github_native_release.py"
    output = run([sys.executable, "-B", script, "verify-build", "--version", version,
                  "--directory", directory, "--gh", gh, "--run-id", str(run_id)],
                 cwd=repo, env=env, timeout=600)
    return output.strip().splitlines()[-1]


def committed_declaration(repo, commit, path, expected):
    rows = run(["git", "-C", repo, "ls-tree", "-z", commit, "--", path])
    if not rows:
        return False
    label = Path(path).name
    require(re.fullmatch(r"100644 blob [0-9a-f]{40}\t" + re.escape(path) + "\x00", rows),
            f"invalid committed {label} declaration")
    blob = run(["git", "-C", repo, "cat-file", "blob", f"{commit}:{path}"], binary=True)
    require(blob == expected, f"invalid committed {label} declaration")
    return True


def candidate_declaration(repo, commit):
    cold = committed_declaration(
        repo, commit, FOUNDATION_ONLY_DECLARATION, b"foundation-only\n")
    baseline = committed_declaration(
        repo, commit, UPDATE_BASELINE_DECLARATION, b"update-baseline\n")
    require(not (cold and baseline),
            "foundation-only and update-baseline declarations are mutually exclusive")
    if cold:
        return CANDIDATE_COLD
    return CANDIDATE_UPDATE_BASELINE if baseline else CANDIDATE_NORMAL


def candidate_kind(bundle, version, commit, tree, repo=None):
    bundle = Path(bundle)
    document = read_json(bundle / INDEX)
    require(isinstance(document, dict) and document.get("version") == version
            and document.get("tag") == "v" + version and document.get("commit") == commit
            and document.get("tree") == tree,
            "candidate index does not match the approved tag, commit and tree")
    source = document.get("source")
    declared = candidate_declaration(ROOT if repo is None else Path(repo), commit)
    names = {INDEX, BUNDLE, f"pivot-{version}-linux-amd64-source.tar"}
    if source == installer.COLD:
        require(declared == CANDIDATE_COLD,
                "three-piece candidate requires a foundation-only declaration")
        kind = CANDIDATE_COLD
    elif source == installer.NATIVE and isinstance(document.get("manifest"), dict):
        update = str(document["manifest"].get("archive_sha256", "")) + ".tar"
        require(DIGEST.fullmatch(update[:-4]), "candidate update asset identity is invalid")
        names.add(update)
        require(declared in {CANDIDATE_NORMAL, CANDIDATE_UPDATE_BASELINE},
                "four-piece candidate cannot use a foundation-only declaration")
        kind = declared
    else:
        raise RuntimeError("candidate index has an unsupported source kind")
    require({path.name for path in bundle.iterdir()} == names,
            "candidate bundle file set does not match its verified index")
    return kind


def verify_candidate_tag(gh, env, tag, commit, tree):
    ref = gh_api(gh, f"repos/{REPOSITORY}/git/ref/tags/{tag}", env=env)
    obj = ref.get("object")
    require(ref.get("ref") == f"refs/tags/{tag}" and isinstance(obj, dict)
            and obj.get("type") == "tag" and SHA.fullmatch(str(obj.get("sha", ""))),
            "candidate tag is not an annotated tag")
    annotation = gh_api(gh, f"repos/{REPOSITORY}/git/tags/{obj['sha']}", env=env)
    target = annotation.get("object")
    require(annotation.get("sha") == obj["sha"] and annotation.get("tag") == tag
            and isinstance(target, dict) and target.get("type") == "commit" and target.get("sha") == commit,
            "candidate annotated tag does not point to the approved commit")
    checked = gh_api(gh, f"repos/{REPOSITORY}/git/commits/{commit}", env=env)
    require(checked.get("sha") == commit and isinstance(checked.get("tree"), dict)
            and checked["tree"].get("sha") == tree,
            "candidate commit tree does not match the approved tree")
    return {"annotation": obj["sha"], "commit": commit, "tree": tree}


def verify_latest_unchanged(gh, env, previous):
    require(valid_previous(previous),
            "preflight previous release identity is incomplete")
    latest = gh_api(gh, f"repos/{REPOSITORY}/releases/latest", env=env)
    require(isinstance(latest, dict) and type(latest.get("id")) is int and latest["id"] > 0
            and latest.get("tag_name") == previous["tag"]
            and latest.get("immutable") is True and latest.get("draft") is False
            and latest.get("prerelease") is False, "immutable Latest changed since preflight")
    require(latest["id"] == previous["id"], "immutable Latest identity changed since preflight")
    assets = latest.get("assets")
    require(isinstance(assets, list) and len(assets) == 4 and all(isinstance(a, dict) for a in assets)
            and all(isinstance(a.get("name"), str) for a in assets) and len({a["name"] for a in assets}) == 4,
            "immutable Latest asset set changed since preflight")
    for asset in assets:
        require(asset.get("state") == "uploaded" and type(asset.get("size")) is int and asset["size"] > 0
                and isinstance(asset.get("digest"), str) and asset["digest"].startswith("sha256:")
                and DIGEST.fullmatch(asset["digest"][7:]),
                "immutable Latest asset metadata is incomplete")
    by_name = {asset["name"]: asset for asset in assets}
    for name, key in ((INDEX, "index_sha256"), (BUNDLE, "bundle_sha256")):
        asset = by_name.get(name)
        require(asset is not None and asset["digest"] == "sha256:" + previous[key],
                "immutable Latest index or proof digest changed since preflight")
    return latest


def baseline_git_environment():
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "empty",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
    }


def extract_bootstrap(source_tar, repo, previous_commit):
    require(isinstance(previous_commit, str) and SHA.fullmatch(previous_commit),
            "previous commit must be a full lowercase 40-character SHA")
    manifest_raw, count = None, 0
    try:
        with tarfile.open(source_tar, "r:") as archive:
            for member in archive:
                count += 1
                require(count <= 8000, "previous source tar has too many members")
                name = member.name
                parts = name.split("/")
                require(name and not name.startswith("/") and "\\" not in name
                        and all(part not in {"", ".", ".."} for part in parts),
                        "previous source tar has an unsafe path")
                require(member.isfile() and not member.issym() and not member.islnk()
                        and not member.linkname, "previous source tar contains a non-regular entry")
                require(0 <= member.size <= SOURCE_LIMIT, "previous source tar member is too large")
                require(name != "files/install/pivot.py",
                        "previous source tar contains a noncanonical embedded bootstrap")
                if name == "manifest.json":
                    require(manifest_raw is None, "previous manifest is duplicated")
                    require(member.size <= MIB, "previous manifest is too large")
                    with archive.extractfile(member) as stream:
                        manifest_raw = stream.read(MIB + 1)
                    require(len(manifest_raw) == member.size,
                            "previous manifest was truncated or its declared size changed")
    except (tarfile.TarError, EOFError) as error:
        raise RuntimeError("previous source tar is truncated or unreadable") from error
    require(manifest_raw is not None, "previous source tar is missing its manifest")
    try:
        manifest = json.loads(manifest_raw)
    except (ValueError, RecursionError) as error:
        raise RuntimeError("previous manifest is not valid JSON") from error
    require(isinstance(manifest, dict), "previous manifest must be a JSON object")
    bootstrap_sha256 = manifest.get("bootstrap_sha256")
    require(isinstance(bootstrap_sha256, str) and DIGEST.fullmatch(bootstrap_sha256),
            "previous manifest bootstrap_sha256 must be a lowercase 64-character digest")
    bootstrap_size = manifest.get("bootstrap_size")
    require(type(bootstrap_size) is int and 0 < bootstrap_size <= MIB,
            "previous manifest bootstrap_size must be an integer between 1 and 1 MiB")
    git_env = baseline_git_environment()
    ref = f"{previous_commit}:install/pivot.py"
    try:
        reported = run(["git", "-C", repo, "cat-file", "-s", ref], env=git_env, timeout=60)
    except RuntimeError as error:
        raise RuntimeError(f"previous install/pivot.py is missing or unreadable: {error}") from None
    require(isinstance(reported, str) and re.fullmatch(r"[0-9]+", reported.strip()),
            "previous bootstrap object size from git is invalid")
    require(int(reported) == bootstrap_size,
            "previous bootstrap size does not match the previous source manifest")
    try:
        bootstrap = run(["git", "-C", repo, "cat-file", "blob", ref],
                        env=git_env, timeout=60, binary=True)
    except RuntimeError as error:
        raise RuntimeError(f"previous install/pivot.py is missing or not a blob: {error}") from None
    require(isinstance(bootstrap, bytes) and len(bootstrap) == bootstrap_size,
            "previous bootstrap size does not match the previous source manifest")
    require(digest(bootstrap) == bootstrap_sha256,
            "previous bootstrap digest does not match the previous source manifest")
    return bootstrap


def download_baseline(gh, env, repo, previous, directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    tag = previous["tag"]
    version = tag[1:]
    source = f"pivot-{version}-linux-amd64-source.tar"
    for name in (INDEX, BUNDLE, source):
        run([gh, "release", "download", tag, "--repo", REPOSITORY, "--pattern", name,
             "--dir", directory, "--clobber"], env=env, timeout=600)
    require(file_digest(directory / INDEX) == previous["index_sha256"]
            and file_digest(directory / BUNDLE) == previous["bundle_sha256"],
            "previous release proof changed while preparing the isolated baseline")
    index = read_json(directory / INDEX)
    require(index.get("tag") == tag and index.get("commit") == previous["commit"]
            and index.get("tree") == previous["tree"]
            and index.get("source_name") == source
            and file_digest(directory / source) == index.get("source_sha256"),
            "previous source artifact does not match its verified index")
    bootstrap = extract_bootstrap(directory / source, repo, previous["commit"])
    target = directory / "bootstrap.py"
    target.write_bytes(bootstrap)
    target.chmod(0o600)
    return {"tag": tag, "version": version, "commit": index["commit"], "tree": index["tree"],
            "bootstrap": str(target), "bootstrap_sha256": digest(bootstrap)}


def bundle_summary(bundle, kind, version):
    bundle, names = Path(bundle), {INDEX, BUNDLE, f"pivot-{version}-linux-amd64-source.tar"}
    if kind in {CANDIDATE_NORMAL, CANDIDATE_UPDATE_BASELINE}:
        document = read_json(bundle / INDEX)
        manifest = document.get("manifest") if isinstance(document, dict) else None
        require(isinstance(manifest, dict) and DIGEST.fullmatch(str(manifest.get("archive_sha256", ""))),
                "four-piece candidate index has no update archive identity")
        names.add(manifest["archive_sha256"] + ".tar")
    elif kind != CANDIDATE_COLD:
        raise RuntimeError("candidate kind is invalid")
    files = sorted(bundle.iterdir())
    require(len(files) == len(names) and {path.name for path in files} == names
            and all(path.is_file() and not path.is_symlink() for path in files),
            "candidate bundle file set does not match its verified kind")
    return {path.name: {"sha256": file_digest(path), "size": path.stat().st_size} for path in files}


def claim_path(state_path, run_id, version):
    return Path(state_path).resolve().parent / f"run-{run_id}-{version}.claim.json"


def save_claim(path, document):
    temporary = Path(str(path) + "." + secrets.token_hex(4))
    with temporary.open("xb") as stream:
        stream.write(json.dumps(document, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o600)
    try:
        os.link(temporary, path)
    except FileExistsError:
        raise RuntimeError("this Actions run was already claimed; never build or accept a second batch") from None
    finally:
        temporary.unlink(missing_ok=True)


def request_id_for(commit, run_id, attempt, task):
    return digest(f"{commit}:{run_id}:{attempt}:{task}".encode())


def make_request(state, baseline, task, remote_root):
    candidate = state["candidate"]
    kind = candidate.get("kind", CANDIDATE_NORMAL)
    request = {
        "schema": "pivot-isolated-acceptance-v1",
        "request_id": request_id_for(candidate["commit"], candidate["run"]["id"], candidate["run"]["attempt"], task),
        "task": REMOTE_TASKS[task], "kind": kind, "run_id": candidate["run"]["id"],
        "tag": candidate["tag"], "version": candidate["version"], "commit": candidate["commit"],
        "tree": candidate["tree"], "bootstrap_sha256": candidate["bootstrap_sha256"],
        "code": remote_root, "bundle": remote_root + "/bundle", "baseline_bootstrap": None,
        "origin": "http://pivot-acceptance.test:18080", "ingress_port": 18080,
        "port": 18771, "root": "/srv/pivot-acceptance/app",
    }
    if kind == CANDIDATE_NORMAL:
        require(isinstance(baseline, dict), "normal candidate requires the verified baseline bootstrap")
        request.update({
            "baseline_version": baseline["version"], "baseline_commit": baseline["commit"],
            "baseline_tree": baseline["tree"], "baseline_bootstrap_sha256": baseline["bootstrap_sha256"],
            "baseline_bootstrap": remote_root + "/baseline/bootstrap.py",
        })
    elif kind == CANDIDATE_COLD:
        require(task == "fresh_install" and baseline is None,
                "cold candidate only runs fresh install without a Web baseline")
    elif kind == CANDIDATE_UPDATE_BASELINE:
        require(task == "fresh_install" and baseline is None,
                "update-baseline candidate only runs fresh install without a Web baseline")
    else:
        raise RuntimeError("candidate kind is invalid")
    return request


def safe_tar_name(member):
    name = member.name[:-1] if member.isdir() and member.name.endswith("/") else member.name
    parts = name.split("/")
    require(name and not name.startswith("/") and "\\" not in name and "\x00" not in name
            and all(part not in {"", ".", ".."} for part in parts),
            "acceptance payload tar contains an unsafe path")
    require(name != "request.json" and parts[0] not in {"bundle", "baseline"},
            "acceptance payload tar conflicts with a reserved path")
    return name


def payload_member(name, *, directory=False, executable=False, size=0):
    member = tarfile.TarInfo(name)
    member.type = tarfile.DIRTYPE if directory else tarfile.REGTYPE
    member.mode = 0o755 if directory or executable else 0o644
    member.size = 0 if directory else size
    member.mtime = member.uid = member.gid = 0
    member.uname = member.gname = ""
    return member


def add_payload_file(output, path, name, *, maximum, mode=0o600):
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= maximum,
                "acceptance payload contains a non-regular or oversized file")
        member = payload_member(name, size=info.st_size)
        member.mode = mode
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            output.addfile(member, stream)
    finally:
        if fd >= 0:
            os.close(fd)


def upload_tree(repo, commit, bundle, baseline, request, archive):
    with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT) as output:
        source_archive = run(["git", "-C", repo, "archive", "--format=tar", commit], binary=True, timeout=120)
        with tarfile.open(fileobj=io.BytesIO(source_archive), mode="r:") as incoming:
            seen, count, total = set(), 0, 0
            for member in incoming:
                count += 1
                require(count <= ACCEPTANCE_MEMBER_LIMIT,
                        "acceptance source archive has too many members")
                name = safe_tar_name(member)
                require(name not in seen, "acceptance source archive contains a duplicate path")
                seen.add(name)
                require((member.isdir() or member.isfile())
                        and not member.issym() and not member.islnk()
                        and not member.isdev() and not member.isfifo()
                        and not member.issparse() and not member.sparse,
                        "acceptance source archive contains an unsupported entry")
                require(0 <= member.size <= ACCEPTANCE_CODE_LIMIT, "acceptance source archive member is oversized")
                total += member.size
                require(total <= ACCEPTANCE_CODE_LIMIT, "acceptance source archive is oversized")
                if member.isdir():
                    output.addfile(payload_member(name, directory=True))
                else:
                    source = incoming.extractfile(member)
                    require(source is not None, "acceptance source archive member is unreadable")
                    sanitized = payload_member(name, executable=bool(member.mode & 0o111), size=member.size)
                    with source:
                        output.addfile(sanitized, source)
        bundle_files = sorted(Path(bundle).iterdir())
        names = {path.name for path in bundle_files}
        source = f"pivot-{request['version']}-linux-amd64-source.tar"
        updates = {name for name in names if name.endswith(".tar") and DIGEST.fullmatch(name[:-4])}
        kind = request.get("kind")
        if kind in {CANDIDATE_NORMAL, CANDIDATE_UPDATE_BASELINE}:
            require(len(bundle_files) == len(names) == 4 and INDEX in names and BUNDLE in names
                    and source in names and len(updates) == 1,
                    "four-piece acceptance bundle must contain the verified four files")
            if kind == CANDIDATE_NORMAL:
                require(isinstance(baseline, dict), "normal acceptance bundle requires the verified baseline")
            else:
                require(baseline is None, "update-baseline acceptance bundle must not carry a baseline")
        elif kind == CANDIDATE_COLD:
            require(len(bundle_files) == len(names) == 3 and names == {INDEX, BUNDLE, source}
                    and baseline is None, "cold acceptance bundle must contain the verified three files")
        else:
            raise RuntimeError("candidate kind is invalid")
        for path in bundle_files:
            maximum = (MIB if path.name == INDEX else 2 * MIB if path.name == BUNDLE
                       else SOURCE_LIMIT if path.name == source else 512 * MIB)
            add_payload_file(output, path, "bundle/" + path.name, maximum=maximum)
        if kind == CANDIDATE_NORMAL:
            add_payload_file(output, baseline["bootstrap"], "baseline/bootstrap.py", maximum=MIB)
        raw = json.dumps(request, sort_keys=True, separators=(",", ":")).encode("ascii")
        member = payload_member("request.json", size=len(raw))
        member.mode = 0o600
        output.addfile(member, io.BytesIO(raw))


@contextmanager
def acceptance_lock(state_path, instance):
    paths = [Path(str(Path(state_path).resolve()) + ".lock")]
    if instance:
        directory = Path(tempfile.gettempdir()) / f"pivot-release-flow-{os.geteuid()}"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
                and info.st_mode & 0o077 == 0, "local acceptance lock directory is not private")
        paths.append(directory / f"host-{instance}.lock")
    fds = []
    try:
        for path in paths:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                info = os.fstat(fd)
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                        and info.st_nlink == 1, "local acceptance lock is not private")
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BaseException as error:
                os.close(fd)
                if isinstance(error, BlockingIOError):
                    raise RuntimeError("another acceptance process is already using this isolated host or state") from None
                raise
            fds.append(fd)
        yield
    finally:
        for fd in reversed(fds):
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def remove_tree(path):
    path = Path(path)
    if not os.path.lexists(path):
        return
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()
    require(not os.path.lexists(path), "temporary acceptance path cleanup did not complete")


def receiver_command(host, sudo, config):
    encoded = base64.b64encode(
        json.dumps(config, sort_keys=True, separators=(",", ":")).encode("ascii")).decode("ascii")
    script = REMOTE_RECEIVER_CODE + REMOTE_RECEIVER_MAIN
    prefix = ["sudo", "-n"] if sudo else []
    inner = shlex.join(prefix + python_command(script, encoded))
    return host + [inner]


def exchange_receiver(argv, archive, expected_instance, *,
                      ready_timeout=120, completion_timeout=3700):
    archive = Path(archive)
    if not archive.is_file() or archive.is_symlink():
        return {"state": "unknown", "error": "local acceptance archive is unavailable"}
    stderr = tempfile.TemporaryFile()
    proc = selector = None
    try:
        proc = subprocess.Popen([str(item) for item in argv], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=stderr, close_fds=True)
        selector = selectors.DefaultSelector()
        out_fd, in_fd = proc.stdout.fileno(), proc.stdin.fileno()
        os.set_blocking(out_fd, False)
        os.set_blocking(in_fd, False)
        selector.register(out_fd, selectors.EVENT_READ)
        pending = bytearray()
        deadline = time.monotonic() + ready_timeout
        while b"\n" not in pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise RuntimeError("isolated receiver did not confirm READY")
            chunk = os.read(out_fd, 65536)
            if not chunk: raise RuntimeError("isolated receiver closed before READY")
            pending.extend(chunk)
            if len(pending) > 131072: raise RuntimeError("isolated receiver READY response is oversized")
        raw_line, _, rest = bytes(pending).partition(b"\n")
        pending = bytearray(rest)
        try:
            report = json.loads(raw_line.decode("utf-8"))
        except (UnicodeError, ValueError):
            raise RuntimeError("isolated receiver READY response is invalid") from None
        if not isinstance(report, dict) or report.get("state") not in {"ready", "refused"}:
            raise RuntimeError("isolated receiver returned an invalid READY confirmation")
        if report["state"] == "refused":
            proc.stdin.close()
            if proc.wait(timeout=30) != 2:
                return {"state": "unknown", "error": "isolated receiver refused with an unexpected exit code"}
            return {"state": "refused", "error": safe_error(report.get("error", "receiver refused"))}
        if report.get("instance") != expected_instance:
            raise RuntimeError("isolated receiver identity differs from the approved instance")
        selector.unregister(out_fd)
        selector.register(in_fd, selectors.EVENT_WRITE)
        deadline = time.monotonic() + completion_timeout

        def send_bytes(block):
            sent = 0
            while sent < len(block):
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise RuntimeError("acceptance payload upload timed out")
                sent += os.write(in_fd, block[sent:])

        with archive.open("rb") as stream:
            block = stream.read(MIB)
            while block:
                send_bytes(block)
                block = stream.read(MIB)
        proc.stdin.close()
        selector.unregister(in_fd)
        selector.register(out_fd, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise RuntimeError("acceptance execution timed out")
            chunk = os.read(out_fd, 65536)
            if not chunk: break
            pending.extend(chunk)
            if len(pending) > 1048576: raise RuntimeError("isolated receiver result is oversized")
        code = proc.wait(timeout=30)
        lines = [line for line in bytes(pending).splitlines() if line.strip()]
        try:
            response = json.loads(lines[-1]) if lines else None
        except ValueError:
            response = None
        if code == 0 and isinstance(response, dict) and response.get("state") in {"completed", "rejected"}:
            return response
        detail = response.get("error") if isinstance(response, dict) else None
        return {"state": "unknown",
                "error": safe_error(detail or f"isolated receiver exited {code} without a confirmed result")}
    except Exception as error:
        return {"state": "unknown", "error": safe_error(error)}
    finally:
        if selector is not None: selector.close()
        if proc is not None:
            for stream in (proc.stdin, proc.stdout):
                if stream is not None and not stream.closed:
                    with suppress(OSError):
                        stream.close()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        stderr.close()


def require_fresh_batch_destination(parent, run_dir, claim, run_id):
    require(not os.path.lexists(run_dir) and not os.path.lexists(claim),
            "run directory or claim already exists for this state; inspect before retrying")
    require(not list(parent.glob(f".run-{run_id}-*")),
            "incomplete candidate staging exists; inspect before retrying")


def require_no_unfinished_execution(state):
    candidate = state.get("candidate")
    if isinstance(candidate, dict):
        require(candidate.get("execution") is None,
                "previous acceptance execution is active or unknown; inspect the isolated host and use a new approval and state file")


def attempt_valid(attempt, number, instance, request_id):
    if (not isinstance(attempt, dict) or type(attempt.get("attempt")) is not int
            or attempt["attempt"] != number or attempt.get("status") not in {"passed", "failed"}
            or not isinstance(attempt.get("at"), str) or not attempt["at"]
            or attempt.get("request_id") != request_id):
        return False
    facts = attempt.get("host_facts")
    if attempt["status"] == "passed":
        return valid_host_facts(facts, instance)
    return facts is None or valid_host_facts(facts, instance)


def validate_task_checks(candidate, instance, kind):
    checks = candidate.get("checks")
    run = candidate.get("run")
    require(isinstance(checks, dict), "candidate test records are missing")
    require(SHA.fullmatch(str(candidate.get("commit", ""))) and isinstance(run, dict)
            and type(run.get("id")) is int and run["id"] > 0
            and type(run.get("attempt")) is int and run["attempt"] > 0,
            "candidate batch identity is incomplete")
    proof = checks.get("artifact_proof")
    require(isinstance(proof, dict) and proof.get("status") == "passed",
            "candidate artifact proof is not recorded as passed")
    mandatory = required_tasks(kind)
    for task in TASKS:
        record = checks.get(task)
        require(isinstance(record, dict), f"{task} evidence is missing")
        attempts = record.get("attempts")
        require(isinstance(attempts, list), f"{task} attempts are invalid")
        status = record.get("status")
        if task not in mandatory:
            require(status == "not_applicable" and attempts == [],
                    f"{task} must remain not applicable with zero attempts")
            continue
        request_id = request_id_for(candidate["commit"], run["id"], run["attempt"], task)
        require(all(attempt_valid(item, index + 1, instance, request_id) for index, item in enumerate(attempts)),
                f"{task} contains invalid or unproven attempts")
        if status == "passed":
            require(attempts and attempts[-1]["status"] == "passed" and not record.get("error"),
                    f"{task} passed without a final verified host receipt")
        elif status == "failed":
            require(attempts and attempts[-1]["status"] == "failed",
                    f"{task} failed without a matching attempt")
        elif status == "pending":
            require(not attempts, f"{task} is pending with existing attempts")
        else:
            raise RuntimeError(f"{task} has an unknown status")


def verify_live_candidate(state, tree, gh, env):
    candidate = state.get("candidate")
    run = candidate.get("run") if isinstance(candidate, dict) else None
    require(isinstance(run, dict) and type(run.get("id")) is int and run["id"] > 0
            and run.get("attempt") == 1 and type(run.get("run_number")) is int and run["run_number"] > 0,
            "candidate run identity is incomplete")
    verify_latest_unchanged(gh, env, state["preflight"]["previous"])
    live_run = candidate_run(gh, env, candidate["version"], candidate["commit"], run["id"])
    require(live_run.get("id") == run["id"] and live_run.get("run_attempt") == 1
            and live_run.get("run_number") == run["run_number"],
            "approved Actions run changed during acceptance")
    live_tag = verify_candidate_tag(gh, env, candidate["tag"], candidate["commit"], tree)
    require(live_tag == candidate.get("tag_verification"),
            "candidate tag verification changed during acceptance")


def resume_candidate(state, args, repo, tree, run_dir, claim, live_run, live_tag):
    candidate = state.get("candidate")
    previous = state["preflight"]["previous"]
    tag = state["preflight"]["tag"]
    require(isinstance(candidate, dict) and candidate.get("evidence_kind") == "real"
            and candidate.get("formal_release") is False
            and (candidate.get("version"), candidate.get("tag"), candidate.get("commit"), candidate.get("tree"))
            == (args.version, tag, args.commit, tree),
            "resume requires a fully registered real candidate batch")
    require(claim.is_file(), "resume requires a completed batch claim")
    recorded = read_json(claim)
    require(isinstance(recorded, dict)
            and (recorded.get("run_id"), recorded.get("attempt"), recorded.get("version"),
                 recorded.get("commit"), recorded.get("tree"), recorded.get("tag"))
            == (args.run_id, 1, args.version, args.commit, tree, tag),
            "resume claim does not match the approved batch")
    run = candidate.get("run")
    require(isinstance(live_run, dict) and live_run.get("id") == args.run_id
            and live_run.get("run_attempt") == 1 and type(live_run.get("run_number")) is int,
            "live approved run identity is invalid")
    require(isinstance(run, dict) and run.get("id") == args.run_id and run.get("attempt") == 1
            and run.get("run_number") == live_run["run_number"] and isinstance(run.get("artifacts"), dict),
            "resume run identity does not match the live approved run")
    require(live_tag == candidate.get("tag_verification"), "candidate tag verification changed")
    require(not run_dir.is_symlink() and run_dir.is_dir() and not claim.is_symlink(),
            "candidate run directory or claim is missing or unsafe")
    bundle, recorded_bundle = run_dir / "bundle", candidate.get("bundle")
    require(isinstance(recorded_bundle, str) and not bundle.is_symlink() and bundle.is_dir()
            and Path(recorded_bundle).is_absolute()
            and Path(recorded_bundle).resolve(strict=False) == bundle.resolve(strict=False),
            "candidate bundle path is not the recorded run directory")
    kind = candidate.get("kind")
    require(candidate_kind(bundle, args.version, args.commit, tree, repo) == kind,
            "candidate kind differs from its verified index")
    artifacts = bundle_summary(bundle, kind, args.version)
    require(artifacts == candidate.get("artifacts") == recorded.get("artifacts")
            and recorded.get("kind") == kind,
            "candidate artifacts no longer match the recorded batch")
    require(candidate.get("bootstrap_sha256") == digest((repo / "install/pivot.py").read_bytes()),
            "candidate bootstrap no longer matches the approved checkout")
    baseline = candidate.get("baseline")
    if kind == CANDIDATE_NORMAL:
        bootstrap = run_dir / "baseline/bootstrap.py"
        require(isinstance(baseline, dict)
                and (baseline.get("tag"), baseline.get("version"), baseline.get("commit"), baseline.get("tree"))
                == (previous["tag"], previous["tag"][1:], previous["commit"], previous["tree"])
                and isinstance(baseline.get("bootstrap"), str) and bootstrap.is_file() and not bootstrap.is_symlink()
                and Path(baseline["bootstrap"]).resolve(strict=False) == bootstrap.resolve(strict=False)
                and file_digest(bootstrap) == baseline.get("bootstrap_sha256"),
                "recorded baseline bootstrap no longer matches")
    else:
        require(baseline is None, "non-normal candidate must not carry a Web baseline")
    validate_task_checks(candidate, approved_host_instance(state), kind)
    return candidate, baseline


def prepare_candidate(state, args, repo, tree, parent, run_dir, claim, gh, env):
    require_fresh_batch_destination(parent, run_dir, claim, args.run_id)
    temporary = Path(tempfile.mkdtemp(prefix=f".run-{args.run_id}-", dir=parent))
    try:
        run = fetch_run_bundle(gh, env, args.version, args.commit, args.run_id, temporary / "bundle")
        verification = verify_candidate_bundle(repo, args.version, temporary / "bundle", gh, env, args.run_id)
        kind = candidate_kind(temporary / "bundle", args.version, args.commit, tree, repo)
        tag_proof = verify_candidate_tag(gh, env, state["preflight"]["tag"], args.commit, tree)
        baseline = (download_baseline(gh, env, repo, state["preflight"]["previous"], temporary / "baseline")
                    if kind == CANDIDATE_NORMAL else None)
        artifacts = bundle_summary(temporary / "bundle", kind, args.version)
        os.rename(temporary, run_dir)
        temporary = None
    except BaseException as error:
        if temporary is not None:
            try:
                remove_tree(temporary)
            except Exception as cleanup:
                raise RuntimeError(f"{safe_error(error)}; staging cleanup failed: {safe_error(cleanup)}") from None
        raise
    if baseline is not None:
        baseline["bootstrap"] = str(run_dir / "baseline/bootstrap.py")
    save_claim(claim, {
        "run_id": args.run_id, "attempt": 1, "version": args.version, "tag": state["preflight"]["tag"],
        "commit": args.commit, "tree": tree, "kind": kind, "artifacts": artifacts,
    })
    checks = {"artifact_proof": {"status": "passed", "detail": verification},
              **{task: {"status": "pending", "attempts": []} for task in TASKS}}
    if kind != CANDIDATE_NORMAL:
        for task in TASKS[1:]:
            checks[task]["status"] = "not_applicable"
    candidate = {
        "evidence_kind": "real", "formal_release": False, "candidate_acceptance": "pending",
        "release_ready": False, "recorded_at": now(), "commit": args.commit, "tree": tree,
        "version": args.version, "tag": state["preflight"]["tag"], "kind": kind, "run": run,
        "bundle": str(run_dir / "bundle"), "baseline": baseline,
        "bootstrap_sha256": digest((repo / "install/pivot.py").read_bytes()), "artifacts": artifacts,
        "artifact_verification": verification, "tag_verification": tag_proof, "checks": checks,
    }
    return candidate, baseline


def execute_remote_task(args, state, baseline, task):
    candidate = state["candidate"]
    instance = approved_host_instance(state)
    host = ssh_argv(args.test_host)
    remote_root = (
        f"{ACCEPTANCE_BASE}/run-{candidate['run']['id']}-{candidate['run']['attempt']}-{REMOTE_TASKS[task]}")
    request = make_request(state, baseline, task, remote_root)
    with tempfile.TemporaryDirectory(prefix="pivot-acceptance-upload-") as temporary:
        archive = Path(temporary) / "payload.tar"
        upload_tree(args.repo, candidate["commit"], candidate["bundle"], baseline, request, archive)
        reset_host(host, args.remote_sudo, instance, args.reset_command)
        config = {
            "base_dir": ACCEPTANCE_BASE, "final_root": remote_root, "host_instance": instance,
            "payload_size": archive.stat().st_size, "payload_sha256": file_digest(archive),
            "member_limit": ACCEPTANCE_MEMBER_LIMIT, "byte_limit": ACCEPTANCE_UNPACK_LIMIT,
            "run_id": candidate["run"]["id"], "task": REMOTE_TASKS[task],
            "runner_timeout": 3600}
        response = exchange_receiver(
            receiver_command(host, args.remote_sudo, config), archive, instance)
    state_name = response.get("state")
    if state_name in {"refused", "rejected"}:
        raise RuntimeError(f"isolated receiver {state_name} the payload: {response.get('error') or state_name}")
    if state_name != "completed":
        raise RuntimeError(f"isolated receiver outcome is unknown: {response.get('error') or 'no confirmation'}")
    result = response.get("result")
    require(isinstance(result, dict) and result.get("status") in {"passed", "failed"},
            "isolated runner did not return a confirmed result")
    require(result.get("request_id") == request["request_id"],
            "isolated runner receipt does not match the current task")
    facts = result.get("host_facts")
    if result["status"] == "passed" or facts is not None:
        require_host_facts(facts, instance)
    return result


def execute_tasks(args, state, baseline, backend="real", verify_live=None):
    candidate = state["candidate"]
    checks, kind = candidate["checks"], candidate.get("kind", CANDIDATE_NORMAL)
    real = backend == "real" and candidate.get("evidence_kind") != "simulation"
    if real:
        require(kind in {CANDIDATE_NORMAL, CANDIDATE_COLD, CANDIDATE_UPDATE_BASELINE},
                "candidate kind is missing")
        require(callable(verify_live), "real acceptance needs live GitHub verification")
        validate_task_checks(candidate, approved_host_instance(state), kind)
        require_no_unfinished_execution(state)
    mandatory = required_tasks(kind)
    for task in TASKS:
        if task not in mandatory:
            continue
        record = checks[task]
        if record.get("status") == "passed":
            continue
        attempt = len(record.get("attempts", [])) + 1
        request_id = None
        if real:
            require(args.test_host and args.reset_command, "real acceptance needs --test-host and an explicit isolated --reset-command")
            verify_live()
            request_id = request_id_for(candidate["commit"], candidate["run"]["id"], candidate["run"]["attempt"], task)
            candidate["execution"] = {"task": task, "attempt": attempt, "state": "active", "started_at": now()}
            candidate["release_ready"] = state["release_ready"] = False
            candidate["candidate_acceptance"] = "pending"
            save_json(args.state, state)
            try:
                result = execute_remote_task(args, state, baseline, task)
                if (not isinstance(result, dict) or result.get("status") not in {"passed", "failed"}
                        or result.get("request_id") != request_id
                        or (result["status"] == "passed" and not isinstance(result.get("host_facts"), dict))):
                    raise RuntimeError("isolated task did not return a confirmed receipt for this task")
                if result.get("host_facts") is not None:
                    require_host_facts(result["host_facts"], approved_host_instance(state))
            except Exception as error:
                candidate["execution"] = {"task": task, "attempt": attempt, "state": "unknown", "at": now(),
                                          "error": safe_error(error)}
                candidate["release_ready"], state["release_ready"] = False, False
                candidate["candidate_acceptance"], candidate["stopped_at"] = "blocked", task
                save_json(args.state, state)
                return False
        else:
            result = backend(task, attempt, state)
        entry = {"attempt": attempt, "at": now(), "status": result.get("status", "failed"),
                 "detail": result.get("detail") or result.get("error")}
        if request_id is not None:
            entry["request_id"] = request_id
        if result.get("host_facts") is not None:
            entry["host_facts"] = result["host_facts"]
        record.setdefault("attempts", []).append(entry)
        record["status"] = entry["status"]
        if result.get("detail"):
            record["detail"] = result["detail"]
        if result.get("error"):
            record["error"] = result["error"]
        else:
            record.pop("error", None)
        candidate.pop("execution", None)
        candidate["recorded_at"] = now()
        if record["status"] != "passed":
            candidate["stopped_at"] = task
            save_json(args.state, state)
            return False
        save_json(args.state, state)
    candidate.pop("stopped_at", None)
    save_json(args.state, state)
    return all(checks[task].get("status") == "passed" for task in mandatory)


def state_host_hint(state):
    record = state.get("preflight") if isinstance(state, dict) else None
    host = record.get("host") if isinstance(record, dict) else None
    instance = host.get("instance") if isinstance(host, dict) else None
    return instance if isinstance(instance, str) and DIGEST.fullmatch(instance) else None


def accept(args):
    state_path = Path(args.state)
    require(state_path.is_file(), "release flow state is missing")
    hint = state_host_hint(read_json(state_path))
    with acceptance_lock(state_path, hint):
        state = read_json(state_path)
        require(isinstance(state, dict), "release flow state is invalid")
        require(state_host_hint(state) == hint,
                "release flow host binding changed while acquiring the acceptance lock")
        if args.resume:
            state["release_ready"] = False
            candidate = state.get("candidate")
            if isinstance(candidate, dict):
                candidate["release_ready"], candidate["candidate_acceptance"] = False, "pending_verification"
            save_json(state_path, state)
        require_no_unfinished_execution(state)
        validate_preflight(state, args.version, args.commit)
        bound = approved_host_instance(state)
        require(type(args.run_id) is int and 0 < args.run_id < 2**53, "approval run ID is invalid")
        require(args.test_host and args.reset_command,
                "real acceptance needs --test-host and an explicit isolated --reset-command")
        repo = Path(args.repo).resolve()
        tree = require_checkout(repo, args.commit)
        require(tree == state["preflight"]["tree"], "checkout tree differs from preflight")
        host, parent = ssh_argv(args.test_host), state_path.resolve().parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        run_dir = parent / f"run-{args.run_id}-{args.version}"
        claim = claim_path(state_path, args.run_id, args.version)
        if args.resume:
            require(not list(parent.glob(f".run-{args.run_id}-*")),
                    "incomplete candidate staging exists; inspect before retrying")
        else:
            require(state.get("candidate") is None,
                    "this state already has a candidate batch; use --resume or a new state file")
            require_fresh_batch_destination(parent, run_dir, claim, args.run_id)
        probe_host(host, args.remote_sudo, expected_instance=bound)
        gh, env = args.gh, github_env(args.gh)
        github_profile(gh, env)
        verify_latest_unchanged(gh, env, state["preflight"]["previous"])
        if args.resume:
            live_run = candidate_run(gh, env, args.version, args.commit, args.run_id)
            live_tag = verify_candidate_tag(gh, env, state["preflight"]["tag"], args.commit, tree)
            candidate, baseline = resume_candidate(state, args, repo, tree, run_dir, claim, live_run, live_tag)
        else:
            candidate, baseline = prepare_candidate(
                state, args, repo, tree, parent, run_dir, claim, gh, env)
            state["candidate"] = candidate
            save_json(state_path, state)
        live = lambda: verify_live_candidate(state, tree, gh, env)
        try:
            ready = execute_tasks(args, state, baseline, verify_live=live)
            if ready:
                live()
        except Exception:
            candidate = state.get("candidate")
            if isinstance(candidate, dict):
                candidate["candidate_acceptance"], candidate["release_ready"] = "blocked", False
            state["release_ready"] = False
            save_json(state_path, state)
            raise
        candidate = state["candidate"]
        publishable = bool(ready and candidate.get("kind") in {CANDIDATE_NORMAL, CANDIDATE_UPDATE_BASELINE})
        candidate["candidate_acceptance"] = "passed" if ready else "blocked"
        candidate["release_ready"], candidate["formal_release"], state["release_ready"] = publishable, False, publishable
        if ready:
            candidate.pop("stopped_at", None)
        save_json(state_path, state)
        print(json.dumps(state, sort_keys=True, indent=2, ensure_ascii=False))
        return 0 if ready else 2


def simulated_task(task, attempt, scenario):
    if scenario == "success":
        return {"status": "passed", "detail": "simulated success"}
    if scenario == "resume" and task == "same_origin_update" and attempt == 1:
        return {"status": "failed", "error": "simulated test-host network interruption"}
    if scenario == "failure" and task == "same_origin_update":
        return {"status": "failed", "error": "simulated candidate verification failure"}
    return {"status": "passed", "detail": "simulated success"}


def simulation_state(scenario, run_number):
    commit = digest(f"simulation-commit-{scenario}".encode())
    tree = digest(f"simulation-tree-{scenario}".encode())
    names = ("pivot-0.1.9-linux-amd64-source.tar", "a" * 64 + ".tar", INDEX, BUNDLE)
    run = {"id": run_number, "attempt": 1, "run_number": 0, "html_url": "simulation://not-a-github-run",
           "artifacts": {name: index + 1 for index, name in enumerate(names)}}
    artifacts = {name: {"sha256": digest(f"{scenario}:{name}".encode()), "size": 123} for name in names}
    checks = {"artifact_proof": {"status": "simulation-only", "attempts": []},
              **{name: {"status": "pending", "attempts": []} for name in TASKS}}
    return {
        "schema": SCHEMA,
        "preflight": {"commit": commit, "tree": tree, "version": "0.1.9", "tag": "v0.1.9",
                      "checks": {"simulation": "passed"}},
        "candidate": {
            "evidence_kind": "simulation", "formal_build": False, "formal_release": False,
            "recorded_at": now(), "commit": commit, "tree": tree, "version": "0.1.9", "tag": "v0.1.9",
            "simulation": scenario, "run": run, "artifacts": artifacts, "checks": checks,
        },
        "release_ready": False,
    }


def rehearse(args):
    output = Path(args.output).resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    arguments = argparse.Namespace(state=None, test_host=None, reset_command=None)
    records = {}
    success = simulation_state("success", 910001)
    arguments.state = output / "success.json"
    execute_tasks(arguments, success, {}, backend=lambda t, a, s: simulated_task(t, a, "success"))
    success["candidate"]["simulated_outcome"] = "passed"
    save_json(arguments.state, success)
    records["success"] = success
    resume = simulation_state("resume", 910002)
    arguments.state = output / "resume.json"
    first = execute_tasks(arguments, resume, {}, backend=lambda t, a, s: simulated_task(t, a, "resume"))
    require(not first and resume["candidate"]["checks"]["fresh_install"]["status"] == "passed"
            and resume["candidate"]["checks"]["same_origin_update"]["status"] == "failed"
            and resume["candidate"]["checks"]["bad_candidate_isolation"]["status"] == "pending",
            "resume rehearsal did not stop at the injected item failure")
    before = {name: len(resume["candidate"]["checks"][name]["attempts"]) for name in TASKS}
    second = execute_tasks(arguments, resume, {}, backend=lambda t, a, s: (
        require(False, "a completed item was rerun")
        if t == "fresh_install" else {"status": "passed", "detail": "simulated resumed success"}))
    require(second
            and len(resume["candidate"]["checks"]["fresh_install"]["attempts"]) == before["fresh_install"]
            and len(resume["candidate"]["checks"]["same_origin_update"]["attempts"])
            == before["same_origin_update"] + 1
            and len(resume["candidate"]["checks"]["bad_candidate_isolation"]["attempts"])
            == before["bad_candidate_isolation"] + 1,
            "resume rehearsal did not skip completed items and continue the failed/pending ones")
    resume["candidate"]["simulated_outcome"] = "passed-after-resume"
    save_json(arguments.state, resume)
    records["resume"] = resume
    failure = simulation_state("failure", 910003)
    arguments.state = output / "failure.json"
    failed = execute_tasks(arguments, failure, {}, backend=lambda t, a, s: simulated_task(t, a, "failure"))
    failure["candidate"]["simulated_outcome"] = "blocked"
    save_json(arguments.state, failure)
    records["failure"] = failure
    require(not failed and failure["candidate"]["stopped_at"] == "same_origin_update"
            and failure["candidate"]["checks"]["bad_candidate_isolation"]["status"] == "pending",
            "failure rehearsal did not stop before later items")
    summary = {
        "kind": "simulation-only", "formal_build": False, "formal_release": False, "real_host_tests": False,
        "note": "No tag, Actions run, Release or host mutation occurred.",
        "scenarios": {name: {"outcome": value["candidate"].get("simulated_outcome"),
                             "attempts": {task: len(value["candidate"]["checks"][task]["attempts"])
                                          for task in TASKS}} for name, value in records.items()},
        "files": ["success.json", "resume.json", "failure.json"],
    }
    save_json(output / "summary.json", summary)
    print(json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False))
    return 0


def status(args):
    state = read_json(args.state)
    if not isinstance(state, dict):
        print(json.dumps({"invalid": True, "release_ready": False}, sort_keys=True, indent=2))
        return
    candidate = state.get("candidate")
    record = state.get("preflight") if isinstance(state.get("preflight"), dict) else {}
    if candidate is None:
        summary = {"evidence_kind": "preflight", "commit": record.get("commit"),
                   "version": record.get("version"), "tag": record.get("tag"),
                   "preflight_checks": record.get("checks"), "release_ready": False}
    elif not isinstance(candidate, dict):
        summary = {"invalid": True, "release_ready": False}
    else:
        checks = candidate.get("checks") if isinstance(candidate.get("checks"), dict) else {}
        summary = {
            "evidence_kind": candidate.get("evidence_kind"), "formal_release": candidate.get("formal_release", False),
            "commit": candidate.get("commit"), "version": candidate.get("version"),
            "tag": candidate.get("tag"), "run": candidate.get("run"),
            "checks": {name: {"status": checks.get(name, {}).get("status"),
                              "attempts": len(checks.get(name, {}).get("attempts", []))}
                       for name in ("artifact_proof",) + TASKS},
            "stopped_at": candidate.get("stopped_at"), "candidate_acceptance": candidate.get("candidate_acceptance"),
            "execution": candidate.get("execution"),
            "release_ready": bool(candidate.get("release_ready") is True and state.get("release_ready") is True),
        }
    print(json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False))


def wait_for_build(gh, env, version, commit):
    tag = "v" + version
    deadline = time.monotonic() + 45 * 60
    while time.monotonic() < deadline:
        page = gh_api(gh, f"repos/{REPOSITORY}/actions/workflows/tag-candidate.yml/runs"
                      f"?event=push&head_sha={commit}&per_page=100", env=env)
        runs = [r for r in page["workflow_runs"] if r["head_branch"] == tag]
        require(len(runs) <= 1, f"multiple runs for {tag}")
        if runs:
            run_info, = runs
            require(run_info["head_sha"] == commit and run_info["run_attempt"] == 1, "unexpected run or rerun")
            if run_info["status"] == "completed":
                require(run_info["conclusion"] == "success", f"build failed: {run_info['html_url']}")
                return run_info["id"]
        time.sleep(15)
    raise RuntimeError(f"build status unknown for {tag}. Check Actions before using --resume")


def release(args):
    """No SSH, previous source package, test VM or persistent release state."""
    repo = Path(args.repo).resolve(strict=True)
    check_git_origin(repo)
    gh = str(Path(args.gh).resolve(strict=True))
    env = github_env(gh)
    tag = "v" + args.version
    native.version_order(args.version)
    commit = run(["git", "-C", repo, "rev-parse", "HEAD"]).strip()
    require_checkout(repo, commit)
    require(candidate_declaration(repo, commit) == CANDIDATE_NORMAL, "only normal releases use this command")
    with tempfile.TemporaryDirectory(prefix="pivot-release-") as temporary:
        work = Path(temporary).resolve()
        if not (args.resume or args.dry_run):
            require(not (repo / native.PIN).exists(), "use the tag-pin workflow from the updated main branch")
            args.commit, args.state, args.gh = commit, work / "preflight.json", gh
            args.test_host, args.execute, args.confirm_tag = None, True, tag
            tag_command(args)
        else:
            verify_candidate_tag(gh, env, tag, commit, require_checkout(repo, commit))
            require(native.gh_release_for_tag(gh, tag) is None, "release or draft exists; inspect before proceeding")
        run_id = wait_for_build(gh, env, args.version, commit)
        bundle = work / "bundle"
        print(f"Verifying {tag}, Actions run {run_id}", flush=True)
        fetch_run_bundle(gh, env, args.version, commit, run_id, bundle)
        checksum, _, published = native.promote(repo, args.version, commit, run_id, bundle, Path(gh),
                                                execute=not args.dry_run, confirm=tag)
        if published:
            print(f"Verified immutable Latest https://github.com/{REPOSITORY}/releases/tag/{tag} · {checksum}")
        else:
            print(f"Verified build only {tag} · {checksum}. No release created.")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    stable = sub.add_parser("release", help="legacy diagnostics, --dry-run only")
    stable.add_argument("version", help="X.Y.Z")
    stable.add_argument("--repo", default=".")
    stable.add_argument("--gh", default=shutil.which("gh") or "gh")
    stable.add_argument("--resume", action="store_true", help="use an existing protected build without tagging")
    stable.add_argument("--dry-run", action="store_true", help="verify an existing protected build without writes")
    stable.set_defaults(function=release)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".")
    common.add_argument("--version", required=True)
    common.add_argument("--commit", required=True)
    common.add_argument("--gh", default=shutil.which("gh") or "gh")
    common.add_argument("--state", type=Path, required=True)
    common.add_argument("--test-host", help="explicit SSH command for an isolated systemd test host")
    common.add_argument("--remote-sudo", action="store_true", help="prefix remote commands with sudo -n")
    sub.add_parser("preflight", parents=[common]).set_defaults(function=preflight)
    tag = sub.add_parser("tag", parents=[common])
    tag.add_argument("--execute", action="store_true")
    tag.add_argument("--confirm-tag")
    tag.set_defaults(function=tag_command)
    accept_parser = sub.add_parser("accept", parents=[common])
    accept_parser.add_argument("--run-id", type=int, required=True)
    accept_parser.add_argument("--resume", action="store_true")
    accept_parser.add_argument("--reset-command", help="admin-provided reset to a fresh isolated snapshot")
    accept_parser.set_defaults(function=accept)
    rehearsal = sub.add_parser("rehearse")
    rehearsal.add_argument("--output", type=Path, required=True)
    rehearsal.set_defaults(function=rehearse)
    report = sub.add_parser("status")
    report.add_argument("--state", type=Path, required=True)
    report.set_defaults(function=status)
    return parser


def safe_error(error):
    return str(error).replace("\n", " ")[:600]


def main():
    parser = build_parser()
    args = parser.parse_args()
    if (args.command == "accept" or args.command == "tag" and args.execute
            or args.command == "release" and not args.dry_run):
        parser.error("legacy publishing and isolated-host execution retired. Use ./pivot release")
    try:
        result = args.function(args)
        return result if isinstance(result, int) else 0
    except Exception as error:
        print(f"Pivot release flow stopped: {safe_error(error)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
