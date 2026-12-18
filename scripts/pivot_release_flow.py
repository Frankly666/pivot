"""Maintainer entry for preflight, one tag build and resumable isolated acceptance.

The command never re-runs a tag build for failed tests and never publishes a
Release. Real tasks use the exact four artifacts from one successful protected
tag run; rehearsal output is always marked simulated.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
import zipfile


REPOSITORY = "Frankly666/pivot-agent-console"
REPOSITORY_ID = 1487027785
WORKFLOW = ".github/workflows/tag-candidate.yml"
TEMPLATE = "packaging/release/workflows/tag-candidate.yml"
INDEX = "pivot-release.json"
BUNDLE = "pivot-release.jsonl"
SCHEMA = "pivot-release-flow-v2"
TASKS = ("fresh_install", "same_origin_update", "bad_candidate_isolation")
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


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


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
    token = run([gh, "auth", "token"], timeout=30).strip()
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
    require(len(releases) < 100 or len(pages[-1]) < 100, "GitHub release history exceeds the bounded page")
    return releases


def approved_git_origin(url):
    url = url.strip()
    scp = re.fullmatch(r"git@github\.com:Frankly666/pivot-agent-console(?:\.git)?", url)
    if scp:
        return True
    parsed = urlsplit(url)
    path = parsed.path.rstrip("/")
    if path not in {"/Frankly666/pivot-agent-console", "/Frankly666/pivot-agent-console.git"}:
        return False
    if parsed.hostname != "github.com" or parsed.query or parsed.fragment or parsed.password is not None:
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
    runs = {"workflow_runs": [
        item for page in pages for item in page["workflow_runs"]
        if isinstance(item, dict)
    ]}
    active = [
        item for item in runs.get("workflow_runs", [])
        if item.get("status") in {"queued", "in_progress", "waiting", "requested", "pending"}
    ]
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
    require(len(listed) < 100 or len(pages[-1]) < 100,
            "GitHub tag ruleset history is incomplete")
    rules = []
    for item in listed:
        if (not isinstance(item, dict) or item.get("target") != "tag"
                or item.get("enforcement") != "active"):
            continue
        rule_id = item.get("id")
        require(type(rule_id) is int and rule_id > 0, "GitHub tag ruleset identity is invalid")
        detail = gh_api(gh, f"repos/{REPOSITORY}/rulesets/{rule_id}", env=env)
        require(isinstance(detail, dict) and detail.get("id") == rule_id,
                "GitHub tag ruleset changed while it was being checked")
        if not v_tag_ruleset(detail):
            continue
        rules.append(detail)
    created = [item for item in rules
               if any(rule.get("type") == "creation" for rule in item.get("rules", [])
                      if isinstance(rule, dict))]
    require(created, "no active tag ruleset restricts creation of refs/tags/v*")

    def bypass(item):
        actors = item.get("bypass_actors")
        if not isinstance(actors, list):
            return None
        return [(actor.get("actor_id"), actor.get("actor_type"), actor.get("bypass_mode"))
                if isinstance(actor, dict) else None for actor in actors]

    require(all(bypass(item) == [(owner_id, "User", "always")] for item in created),
            "v* tag creation must be restricted to the repository owner only")
    immutable = [item for item in rules
                 if {"update", "deletion"} & {
                     rule.get("type") for rule in item.get("rules", []) if isinstance(rule, dict)}]
    kinds = {rule.get("type") for item in immutable for rule in item.get("rules", [])
             if isinstance(rule, dict) and rule.get("type") in {"update", "deletion"}}
    require(kinds == {"update", "deletion"}
            and all(bypass(item) == [] for item in immutable),
            "v* tags must reject updates and deletion without bypass actors")
    return {
        "creation": sorted(item["id"] for item in created),
        "immutable": sorted(item["id"] for item in immutable),
        "owner_id": owner_id,
    }


def check_repository_controls(repo, commit, gh, env, owner_id):
    workflow = Path(repo) / WORKFLOW
    template = Path(repo) / TEMPLATE
    require(workflow.read_bytes() == template.read_bytes(),
            "active tag workflow differs from its reviewed template")
    variables = {}
    for name in ("PIVOT_CI_PYTHON_LOCK_SHA256", "PIVOT_RUNTIME_PYTHON_LOCK_SHA256",
                 "PIVOT_FRONTEND_LOCK_SHA256"):
        variables[name] = run([gh, "variable", "get", name, "--repo", REPOSITORY],
                              env=env, timeout=30).strip()
        require(DIGEST.fullmatch(variables[name]), f"repository variable {name} is missing or invalid")
    require(variables["PIVOT_CI_PYTHON_LOCK_SHA256"] == file_digest(
        Path(repo) / "packaging/release/python-linux-amd64.lock"),
        "CI Python lock differs from its protected variable")
    require(variables["PIVOT_RUNTIME_PYTHON_LOCK_SHA256"] == file_digest(
        Path(repo) / "packaging/release/python-runtime-linux-amd64.lock"),
        "runtime Python lock differs from its protected variable")
    require(variables["PIVOT_FRONTEND_LOCK_SHA256"] == file_digest(
        Path(repo) / "frontend/package-lock.json"),
        "frontend lock differs from its protected variable")
    run([sys.executable, "-I", "-B", Path(repo) / "packaging/release/check_main_acceptance.py",
         "--commit", commit], cwd=repo, env=env, timeout=120)
    tags = check_tag_protection(gh, env, owner_id)
    return variables, tags


def verify_previous(repo, version, commit, gh, env, directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    run([sys.executable, "-I", "-B", Path(repo) / "packaging/release/check_previous_release.py",
         "verify", "--directory", directory, "--version", version, "--commit", commit],
        cwd=repo, env=env, timeout=600)
    document = read_json(directory / INDEX)
    return {
        "tag": document["tag"],
        "commit": document["commit"],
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


HOST_PROBE = r"""
import json, os, platform, pathlib, socket, stat, sys
marker = pathlib.Path("/etc/pivot2-acceptance/isolated")
data = b"pivot2-isolated-acceptance-v1\n"
problems = []
if platform.system() != "Linux" or platform.machine() != "x86_64":
    problems.append("not Linux x86_64")
if sys.version_info < (3, 11):
    problems.append("system /usr/bin/python3 is older than 3.11")
try:
    pid1 = pathlib.Path("/proc/1/comm").read_text().strip()
except OSError:
    pid1 = ""
if pid1 != "systemd" or not pathlib.Path("/run/systemd/system").is_dir():
    problems.append("PID 1 is not systemd")
for port in (18080, 18771, 18772, 18773, 18774):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", port))
    except OSError:
        problems.append("occupied acceptance loopback port: " + str(port))
try:
    info = marker.lstat()
    parent = marker.parent.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or info.st_nlink != 1 or marker.read_bytes() != data
            or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0
            or parent.st_mode & 0o022):
        problems.append("isolated acceptance marker is invalid")
except OSError:
    problems.append("isolated acceptance marker is absent")
for path in ("/etc/systemd/system/pivot2-v1.service", "/etc/pivot2-v1",
             "/var/lib/pivot2-v1-updater", "/usr/local/libexec/pivot2-v1"):
    if os.path.lexists(path):
        problems.append("existing Pivot path: " + path)
print(json.dumps({"ok": not problems, "problems": problems, "pid1": pid1,
                  "machine": platform.machine(), "uid": os.geteuid()}, sort_keys=True))
"""

REMOTE_PREPARE = r"""
import os, pathlib, shutil, sys
base = pathlib.Path("/var/lib/pivot2-acceptance")
base.mkdir(mode=0o755, parents=True, exist_ok=True)
os.chmod(base, 0o755)
def clear(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists() or path.is_symlink():
        path.unlink()
for name in ("proven-candidate", "candidate-copy", "pivot.py", "baseline-pivot.py"):
    clear(base / name)
for path in base.iterdir():
    if path.name.startswith("run-"):
        clear(path)
target = pathlib.Path(sys.argv[1])
if target.parent != base or not target.name.startswith("run-"):
    raise SystemExit("invalid isolated acceptance work directory")
target.mkdir(mode=0o755, parents=True)
"""


def probe_host(host, sudo):
    output = remote(host, ["/usr/bin/python3", "-I", "-B", "-c", HOST_PROBE],
                    sudo=sudo, timeout=60).strip()
    report = json.loads(output.splitlines()[-1])
    require(report.get("ok") is True, "; ".join(report.get("problems") or ["test host preflight failed"]))
    require(report.get("uid") == 0, "test host probe must run as root; use --remote-sudo when needed")
    return report


def preflight(args):
    require(VERSION.fullmatch(args.version), "release version must have three numeric components")
    repo = Path(args.repo).resolve()
    require(repo.is_dir(), "checkout is missing")
    check_git_origin(repo)
    run(["git", "-C", repo, "fetch", "origin", "--tags", "--prune"], timeout=120)
    head = run(["git", "-C", repo, "rev-parse", "HEAD"]).strip()
    remote_main = run(["git", "-C", repo, "rev-parse", "origin/main"]).strip()
    commit = args.commit or remote_main
    require(SHA.fullmatch(commit) and commit == remote_main, "release commit must be the current remote main")
    require(head == commit, "checkout HEAD must be the exact release commit")
    require(not run(["git", "-C", repo, "status", "--porcelain"]).strip(),
            "checkout must be clean before preflight")
    state_path = Path(args.state)
    if state_path.exists():
        existing = read_json(state_path)
        recorded = existing.get("preflight", {}) if isinstance(existing, dict) else {}
        require(isinstance(existing, dict) and existing.get("candidate") is None
                and recorded.get("version") == args.version and recorded.get("commit") == commit,
                "state already contains another release or candidate evidence; use a new state file")
    tree = run(["git", "-C", repo, "rev-parse", commit + "^{tree}"]).strip()
    require(SHA.fullmatch(tree), "cannot resolve the release tree")
    gh = args.gh
    env = github_env(gh)
    repository = github_profile(gh, env)
    owner = repository.get("owner")
    require(isinstance(owner, dict) and type(owner.get("id")) is int and owner["id"] > 0,
            "repository owner identity is missing")
    controls, tag_rules = check_repository_controls(repo, commit, gh, env, owner["id"])
    tag = check_remote_availability(repo, args.version, commit, gh, env)
    with tempfile.TemporaryDirectory(prefix="pivot-previous-") as temporary:
        previous = verify_previous(repo, args.version, commit, gh, env, Path(temporary) / "previous")
    host = probe_host(ssh_argv(args.test_host), args.remote_sudo) if args.test_host else None
    record = {
        "recorded_at": now(),
        "commit": commit,
        "tree": tree,
        "version": args.version,
        "tag": tag,
        "previous": previous,
        "lock_variables": controls,
        "tag_rules": tag_rules,
        "checks": {
            "repository_identity": "passed",
            "main_release_line": "passed",
            "previous_release_proof": "passed",
            "tag_and_release_available": "passed",
            "workflow_and_lock_pins": "passed",
            "tag_protection": "passed",
            "isolated_host": "passed" if host else "not_checked",
        },
        "host": host,
    }
    state = {"schema": SCHEMA, "preflight": record, "candidate": None}
    save_json(args.state, state)
    print(json.dumps(state, sort_keys=True, indent=2, ensure_ascii=False))
    return state


def require_preflight(state_path, version, commit):
    state = read_json(state_path)
    record = state.get("preflight")
    require(state.get("schema") == SCHEMA and isinstance(record, dict)
            and record.get("version") == version and record.get("commit") == commit
            and all(record.get("checks", {}).get(name) == "passed" for name in (
                "repository_identity", "main_release_line", "previous_release_proof",
                "tag_and_release_available", "workflow_and_lock_pins", "tag_protection",
                "isolated_host")),
            "run a fresh successful preflight for this exact commit and version")
    return state


def require_checkout(repo, commit):
    head = run(["git", "-C", repo, "rev-parse", "HEAD"]).strip()
    require(head == commit, "release flow must run from a checkout at the exact candidate commit")
    require(not run(["git", "-C", repo, "status", "--porcelain"]).strip(),
            "release flow checkout must be clean")
    tree = run(["git", "-C", repo, "rev-parse", commit + "^{tree}"]).strip()
    require(SHA.fullmatch(tree), "cannot resolve the candidate tree")
    return tree


def tag_command(args):
    state = preflight(args)
    require(state["preflight"]["checks"].get("isolated_host") == "passed",
            "tagging requires a successful read-only preflight of the isolated systemd host")
    tag = state["preflight"]["tag"]
    commands = [
        ["git", "-C", args.repo, "tag", "-a", tag, args.commit, "-m", f"Pivot {tag}"],
        ["git", "-C", args.repo, "push", "origin", f"refs/tags/{tag}"],
    ]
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
    print(f"Pushed annotated tag {tag}; wait for the protected workflow build.")


def download_artifact(gh, env, artifact_id, target):
    target = Path(target)
    argv = [gh, "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip"]
    with target.open("xb") as output:
        result = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.PIPE, timeout=600)
    if result.returncode:
        target.unlink(missing_ok=True)
        diagnostic = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(diagnostic[-600:] if diagnostic else "GitHub artifact download failed")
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


def fetch_run_bundle(gh, env, version, commit, run_id, directory):
    run_info = gh_api(gh, f"repos/{REPOSITORY}/actions/runs/{run_id}", env=env)
    require(run_info.get("repository", {}).get("id") == REPOSITORY_ID
            and run_info.get("head_sha") == commit
            and run_info.get("event") == "push"
            and run_info.get("path") == WORKFLOW
            and run_info.get("status") == "completed"
            and run_info.get("conclusion") == "success",
            "the selected Actions run is not one successful exact-commit tag build")
    tag = "v" + version
    require(run_info.get("head_branch") == tag, "the selected Actions run is not for the exact release tag")
    attempt = run_info.get("run_attempt")
    number = run_info.get("run_number")
    require(type(attempt) is int and attempt == 1,
            "the selected Actions run was retried; build the tag once and use its first attempt")
    require(type(number) is int and number > 0, "the selected Actions run has no build number")
    artifacts = gh_api(gh, f"repos/{REPOSITORY}/actions/runs/{run_id}/artifacts?per_page=100", env=env)
    items = artifacts.get("artifacts")
    expected_prefixes = ("pivot-payloads-", "pivot-index-", "pivot-proof-")
    require(isinstance(items, list) and artifacts.get("total_count") == len(items) == 3,
            "the selected run must expose exactly three artifacts")
    selected = []
    for prefix in expected_prefixes:
        match = [item for item in items if item.get("name", "").startswith(prefix)]
        require(len(match) == 1 and match[0].get("name") == prefix + f"{run_id}-{attempt}"
                and match[0].get("expired") is False, "the selected run has a foreign or expired artifact")
        selected.append(match[0])
    require(len({item["id"] for item in selected}) == 3, "duplicate Actions artifact identity")
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    files = set()
    for item in selected:
        archive = directory / f".{item['id']}.zip"
        download_artifact(gh, env, item["id"], archive)
        files |= extract_artifact(archive, directory)
        archive.unlink()
    source = f"pivot-{version}-linux-amd64-source.tar"
    tar_files = {name for name in files if name.endswith(".tar")}
    require(INDEX in files and BUNDLE in files and source in tar_files
            and len(tar_files) == 2
            and any(DIGEST.fullmatch(name[:-4]) for name in tar_files - {source})
            and len(files) == 4,
            "the three run artifacts do not form exactly the four reviewed release files")
    return {
        "id": run_id,
        "attempt": attempt,
        "number": number,
        "html_url": run_info.get("html_url"),
        "artifacts": {item["name"]: item["id"] for item in selected},
    }


def verify_candidate_bundle(repo, version, directory, gh, env):
    script = Path(repo) / "scripts/pivot_github_native_release.py"
    output = run([sys.executable, "-B", script, "verify-build", "--version", version,
                  "--directory", directory, "--gh", gh], cwd=repo, env=env, timeout=600)
    return output.strip().splitlines()[-1]


def verify_candidate_tag(gh, env, tag, commit, tree):
    ref = gh_api(gh, f"repos/{REPOSITORY}/git/ref/tags/{tag}", env=env)
    obj = ref.get("object")
    require(ref.get("ref") == f"refs/tags/{tag}" and isinstance(obj, dict)
            and obj.get("type") == "tag" and SHA.fullmatch(str(obj.get("sha", ""))),
            "candidate tag is not an annotated tag")
    annotation = gh_api(gh, f"repos/{REPOSITORY}/git/tags/{obj['sha']}", env=env)
    target = annotation.get("object")
    require(annotation.get("sha") == obj["sha"] and annotation.get("tag") == tag
            and isinstance(target, dict) and target.get("type") == "commit"
            and target.get("sha") == commit,
            "candidate annotated tag does not point to the approved commit")
    checked = gh_api(gh, f"repos/{REPOSITORY}/git/commits/{commit}", env=env)
    require(checked.get("sha") == commit and isinstance(checked.get("tree"), dict)
            and checked["tree"].get("sha") == tree,
            "candidate commit tree does not match the approved tree")
    return {"annotation": obj["sha"], "commit": commit, "tree": tree}


def extract_bootstrap(source_tar):
    manifest_raw = None
    bootstrap = None
    count = 0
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
            if name == "manifest.json":
                require(manifest_raw is None and member.size <= MIB, "previous manifest is missing or duplicated")
                with archive.extractfile(member) as stream:
                    manifest_raw = stream.read(MIB + 1)
                require(len(manifest_raw) == member.size, "previous manifest was truncated")
            elif name == "files/install/pivot.py":
                require(bootstrap is None and member.size <= MIB, "previous bootstrap is missing or duplicated")
                with archive.extractfile(member) as stream:
                    bootstrap = stream.read(MIB + 1)
                require(len(bootstrap) == member.size, "previous bootstrap was truncated")
    require(manifest_raw is not None and bootstrap is not None,
            "previous source tar lacks its manifest or bootstrap")
    manifest = json.loads(manifest_raw)
    require(isinstance(manifest, dict)
            and manifest.get("bootstrap_sha256") == digest(bootstrap),
            "previous bootstrap does not match its independent snapshot manifest")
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
            and index.get("source_name") == source
            and file_digest(directory / source) == index.get("source_sha256"),
            "previous source artifact does not match its verified index")
    bootstrap = extract_bootstrap(directory / source)
    target = directory / "bootstrap.py"
    target.write_bytes(bootstrap)
    target.chmod(0o600)
    return {
        "tag": tag,
        "version": version,
        "commit": index["commit"],
        "tree": index["tree"],
        "bootstrap": str(target),
        "bootstrap_sha256": digest(bootstrap),
    }


def bundle_summary(bundle):
    bundle = Path(bundle)
    files = sorted(bundle.iterdir())
    require(len(files) == 4 and all(path.is_file() and not path.is_symlink() for path in files),
            "candidate bundle must contain exactly four regular files")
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


def make_request(state, baseline, task, remote_root):
    candidate = state["candidate"]
    return {
        "schema": "pivot-isolated-acceptance-v1",
        "request_id": hashlib.sha256(
            f"{candidate['commit']}:{candidate['run']['id']}:{candidate['run']['attempt']}:{task}".encode()
        ).hexdigest(),
        "task": REMOTE_TASKS[task],
        "tag": candidate["tag"],
        "version": candidate["version"],
        "commit": candidate["commit"],
        "tree": candidate["tree"],
        "bootstrap_sha256": candidate["bootstrap_sha256"],
        "baseline_version": baseline["version"],
        "baseline_commit": baseline["commit"],
        "baseline_tree": baseline["tree"],
        "baseline_bootstrap_sha256": baseline["bootstrap_sha256"],
        "code": remote_root,
        "bundle": remote_root + "/bundle",
        "baseline_bootstrap": remote_root + "/baseline/bootstrap.py",
        "origin": "http://pivot-acceptance.test:18080",
        "ingress_port": 18080,
        "port": 18771,
        "root": "/srv/pivot-acceptance/app",
    }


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
    member.mtime = 0
    member.uid = member.gid = 0
    member.uname = member.gname = ""
    return member


def add_payload_file(output, path, name, *, maximum, mode=0o600):
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and 0 < info.st_size <= maximum,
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
        source_archive = run(["git", "-C", repo, "archive", "--format=tar", commit], binary=True,
                             timeout=120)
        with tarfile.open(fileobj=io.BytesIO(source_archive), mode="r:") as incoming:
            seen = set()
            count = 0
            total = 0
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
                require(0 <= member.size <= ACCEPTANCE_CODE_LIMIT,
                        "acceptance source archive member is oversized")
                total += member.size
                require(total <= ACCEPTANCE_CODE_LIMIT,
                        "acceptance source archive is oversized")
                if member.isdir():
                    output.addfile(payload_member(name, directory=True))
                else:
                    source = incoming.extractfile(member)
                    require(source is not None, "acceptance source archive member is unreadable")
                    sanitized = payload_member(
                        name, executable=bool(member.mode & 0o111), size=member.size)
                    with source:
                        output.addfile(sanitized, source)
        bundle_files = sorted(Path(bundle).iterdir())
        names = {path.name for path in bundle_files}
        source = f"pivot-{request['version']}-linux-amd64-source.tar"
        updates = {name for name in names if name.endswith(".tar") and DIGEST.fullmatch(name[:-4])}
        require(len(bundle_files) == len(names) == 4 and INDEX in names and BUNDLE in names
                and source in names and len(updates) == 1,
                "acceptance bundle must contain exactly the expected four files")
        for path in bundle_files:
            maximum = MIB if path.name == INDEX else 2 * MIB if path.name == BUNDLE else SOURCE_LIMIT
            add_payload_file(output, path, "bundle/" + path.name, maximum=maximum)
        add_payload_file(output, baseline["bootstrap"], "baseline/bootstrap.py", maximum=MIB)
        raw = json.dumps(request, sort_keys=True, separators=(",", ":")).encode("ascii")
        member = payload_member("request.json", size=len(raw))
        member.mode = 0o600
        output.addfile(member, io.BytesIO(raw))


def execute_remote_task(args, state, baseline, task):
    candidate = state["candidate"]
    host = ssh_argv(args.test_host)
    remote_root = (
        f"/var/lib/pivot2-acceptance/run-{candidate['run']['id']}-"
        f"{candidate['run']['attempt']}-{REMOTE_TASKS[task]}"
    )
    if args.reset_command:
        remote(host, ["/bin/sh", "-c", args.reset_command], sudo=args.remote_sudo, timeout=900)
    remote(host, ["/usr/bin/python3", "-I", "-B", "-c", REMOTE_PREPARE, remote_root],
           sudo=args.remote_sudo, timeout=120)
    request = make_request(state, baseline, task, remote_root)
    with tempfile.TemporaryDirectory(prefix="pivot-acceptance-upload-") as temporary:
        archive = Path(temporary) / "payload.tar"
        upload_tree(args.repo, candidate["commit"], candidate["bundle"], baseline, request, archive)
        with archive.open("rb") as stream:
            remote(host, ["tar", "--no-same-owner", "--no-same-permissions",
                          "-xf", "-", "-C", remote_root],
                   sudo=args.remote_sudo, input_data=stream, timeout=900)
    output = remote(host, ["/usr/bin/python3", "-I", "-B",
                           remote_root + "/packaging/acceptance/isolated_runner.py",
                           "--request", remote_root + "/request.json"],
                    sudo=args.remote_sudo, timeout=3600)
    lines = [line for line in output.splitlines() if line.strip()]
    require(lines, "isolated runner returned no result")
    result = json.loads(lines[-1])
    require(isinstance(result, dict), "isolated runner result is invalid")
    return result


def execute_tasks(args, state, baseline, backend="real"):
    candidate = state["candidate"]
    checks = candidate["checks"]
    for task in TASKS:
        record = checks[task]
        if record.get("status") == "passed":
            continue
        attempt = len(record.get("attempts", [])) + 1
        if backend == "real":
            require(args.test_host and args.reset_command,
                    "real acceptance needs --test-host and an explicit isolated --reset-command")
            try:
                result = execute_remote_task(args, state, baseline, task)
            except Exception as error:
                result = {"status": "failed", "error": safe_error(error)}
        else:
            result = backend(task, attempt, state)
        record.setdefault("attempts", []).append({
            "attempt": attempt,
            "at": now(),
            "status": result.get("status", "failed"),
            "detail": result.get("detail") or result.get("error"),
        })
        record["status"] = result.get("status", "failed")
        if result.get("detail"):
            record["detail"] = result["detail"]
        if result.get("error"):
            record["error"] = result["error"]
        else:
            record.pop("error", None)
        candidate["recorded_at"] = now()
        if record["status"] != "passed":
            candidate["stopped_at"] = task
            save_json(args.state, state)
            return False
        save_json(args.state, state)
    candidate.pop("stopped_at", None)
    save_json(args.state, state)
    return all(checks[task].get("status") == "passed" for task in TASKS)


def accept(args):
    state = require_preflight(args.state, args.version, args.commit)
    repo = Path(args.repo).resolve()
    tree = require_checkout(repo, args.commit)
    require(tree == state["preflight"]["tree"], "checkout tree differs from preflight")
    require(args.test_host and args.reset_command,
            "real acceptance needs --test-host and an explicit isolated --reset-command")
    run_dir = args.state.resolve().parent / f"run-{args.run_id}-{args.version}"
    claim = claim_path(args.state, args.run_id, args.version)
    artifacts = None
    verification = None
    tag_proof = None
    if args.resume:
        require(claim.is_file(), "no recorded batch claim exists for this run; cannot resume offline")
        recorded = read_json(claim)
        candidate = state.get("candidate")
        require(isinstance(candidate, dict) and candidate.get("evidence_kind") == "real"
                and candidate.get("commit") == args.commit and candidate.get("tree") == tree
                and candidate.get("version") == args.version
                and candidate.get("tag") == state["preflight"]["tag"]
                and candidate.get("run", {}).get("id") == args.run_id
                and candidate.get("run", {}).get("attempt") == 1
                and Path(candidate.get("bundle", "")).parent == run_dir,
                "resume does not match the recorded run or batch")
        actual = bundle_summary(run_dir / "bundle")
        require(actual == candidate.get("artifacts") == recorded.get("artifacts"),
                "resume batch no longer matches its recorded evidence")
        require(recorded.get("commit") == args.commit and recorded.get("version") == args.version
                and recorded.get("run_id") == args.run_id and recorded.get("attempt") == 1,
                "resume claim differs from the recorded commit, version or run")
        baseline = candidate["baseline"]
        require(Path(baseline["bootstrap"]).is_file()
                and file_digest(baseline["bootstrap"]) == baseline["bootstrap_sha256"]
                and digest((repo / "install/pivot.py").read_bytes()) == candidate["bootstrap_sha256"],
                "recorded bootstrap evidence no longer matches")
    else:
        require(state.get("candidate") is None,
                "this state already has a candidate batch; use --resume or a new state file")
        require(not run_dir.exists() and not claim.exists(),
                "run directory or claim already exists for this state; inspect before retrying")
        gh = args.gh
        env = github_env(gh)
        github_profile(gh, env)
        parent = args.state.resolve().parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".run-{args.run_id}-", dir=parent))
        try:
            run = fetch_run_bundle(gh, env, args.version, args.commit, args.run_id,
                                   temporary / "bundle")
            verification = verify_candidate_bundle(repo, args.version, temporary / "bundle", gh, env)
            index = read_json(temporary / "bundle" / INDEX)
            require(index.get("tag") == state["preflight"]["tag"]
                    and index.get("commit") == args.commit and index.get("tree") == tree,
                    "verified candidate index does not match the preflight tag, commit and tree")
            tag_proof = verify_candidate_tag(gh, env, index["tag"], args.commit, tree)
            download_baseline(gh, env, repo, state["preflight"]["previous"], temporary / "baseline")
            os.rename(temporary, run_dir)
            temporary = None
        except BaseException:
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)
            raise
        baseline = {
            "tag": state["preflight"]["previous"]["tag"],
            "version": state["preflight"]["previous"]["tag"][1:],
            "commit": state["preflight"]["previous"]["commit"],
            "tree": read_json(run_dir / "baseline" / INDEX)["tree"],
            "bootstrap": str(run_dir / "baseline" / "bootstrap.py"),
            "bootstrap_sha256": file_digest(run_dir / "baseline" / "bootstrap.py"),
        }
        artifacts = bundle_summary(run_dir / "bundle")
        save_claim(claim, {
            "run_id": args.run_id,
            "attempt": run["attempt"],
            "version": args.version,
            "commit": args.commit,
            "artifacts": artifacts,
        })
        candidate = {
            "evidence_kind": "real",
            "formal_release": False,
            "recorded_at": now(),
            "commit": args.commit,
            "tree": tree,
            "version": args.version,
            "tag": state["preflight"]["tag"],
            "run": run,
            "bundle": str(run_dir / "bundle"),
            "baseline": baseline,
            "bootstrap_sha256": digest((repo / "install/pivot.py").read_bytes()),
            "artifacts": artifacts,
            "artifact_verification": verification,
            "tag_verification": tag_proof,
            "checks": {
                "artifact_proof": {"status": "passed", "detail": verification},
                **{name: {"status": "pending", "attempts": []} for name in TASKS},
            },
        }
        state["candidate"] = candidate
        save_json(args.state, state)
    if args.resume:
        state = read_json(args.state)
        candidate = state["candidate"]
        baseline = candidate["baseline"]
    ready = execute_tasks(args, state, baseline)
    candidate = state["candidate"]
    candidate["candidate_acceptance"] = "passed" if ready else "blocked"
    candidate["release_ready"] = ready
    candidate["formal_release"] = False
    if ready:
        candidate.pop("stopped_at", None)
    state["release_ready"] = ready
    save_json(args.state, state)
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
    return {
        "schema": SCHEMA,
        "preflight": {
            "commit": commit,
            "tree": tree,
            "version": "0.1.9",
            "tag": "v0.1.9",
            "checks": {"simulation": "passed"},
        },
        "candidate": {
            "evidence_kind": "simulation",
            "formal_build": False,
            "formal_release": False,
            "recorded_at": now(),
            "commit": commit,
            "tree": tree,
            "version": "0.1.9",
            "tag": "v0.1.9",
            "simulation": scenario,
            "run": {
                "id": run_number,
                "attempt": 1,
                "number": 0,
                "html_url": "simulation://not-a-github-run",
                "artifacts": {name: index + 1 for index, name in enumerate(names)},
            },
            "artifacts": {name: {"sha256": digest(f"{scenario}:{name}".encode()), "size": 123}
                          for name in names},
            "checks": {
                "artifact_proof": {"status": "simulation-only", "attempts": []},
                **{name: {"status": "pending", "attempts": []} for name in TASKS},
            },
        },
        "release_ready": False,
    }


def rehearse(args):
    output = Path(args.output).resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=True)

    class Arguments:
        state = None
        test_host = None
        reset_command = None

    records = {}
    success = simulation_state("success", 910001)
    arguments = Arguments()
    arguments.state = output / "success.json"
    execute_tasks(arguments, success, {}, backend=lambda task, attempt, state: simulated_task(
        task, attempt, "success"))
    success["candidate"]["simulated_outcome"] = "passed"
    save_json(arguments.state, success)
    records["success"] = success

    resume = simulation_state("resume", 910002)
    arguments.state = output / "resume.json"
    first = execute_tasks(arguments, resume, {}, backend=lambda task, attempt, state: simulated_task(
        task, attempt, "resume"))
    require(not first and resume["candidate"]["checks"]["fresh_install"]["status"] == "passed"
            and resume["candidate"]["checks"]["same_origin_update"]["status"] == "failed"
            and resume["candidate"]["checks"]["bad_candidate_isolation"]["status"] == "pending",
            "resume rehearsal did not stop at the injected item failure")
    before = {name: len(resume["candidate"]["checks"][name]["attempts"]) for name in TASKS}
    second = execute_tasks(arguments, resume, {}, backend=lambda task, attempt, state: (
        require(False, "a completed item was rerun")
        if task == "fresh_install" else {"status": "passed", "detail": "simulated resumed success"}))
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
    failed = execute_tasks(arguments, failure, {}, backend=lambda task, attempt, state: simulated_task(
        task, attempt, "failure"))
    failure["candidate"]["simulated_outcome"] = "blocked"
    save_json(arguments.state, failure)
    records["failure"] = failure
    require(not failed and failure["candidate"]["stopped_at"] == "same_origin_update"
            and failure["candidate"]["checks"]["bad_candidate_isolation"]["status"] == "pending",
            "failure rehearsal did not stop before later items")
    summary = {
        "kind": "simulation-only",
        "formal_build": False,
        "formal_release": False,
        "real_host_tests": False,
        "note": "No tag, Actions run, Release or host mutation occurred.",
        "scenarios": {
            name: {
                "outcome": value["candidate"].get("simulated_outcome"),
                "attempts": {task: len(value["candidate"]["checks"][task]["attempts"]) for task in TASKS},
            }
            for name, value in records.items()
        },
        "files": ["success.json", "resume.json", "failure.json"],
    }
    save_json(output / "summary.json", summary)
    print(json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False))
    return 0


def status(args):
    state = read_json(args.state)
    candidate = state.get("candidate")
    if candidate is None:
        summary = {
            "evidence_kind": "preflight",
            "commit": state.get("preflight", {}).get("commit"),
            "version": state.get("preflight", {}).get("version"),
            "tag": state.get("preflight", {}).get("tag"),
            "preflight_checks": state.get("preflight", {}).get("checks"),
            "release_ready": False,
        }
    else:
        summary = {
            "evidence_kind": candidate.get("evidence_kind"),
            "formal_release": candidate.get("formal_release", False),
            "commit": candidate.get("commit"),
            "version": candidate.get("version"),
            "tag": candidate.get("tag"),
            "run": candidate.get("run"),
            "checks": {
                name: {
                    "status": candidate.get("checks", {}).get(name, {}).get("status"),
                    "attempts": len(candidate.get("checks", {}).get(name, {}).get("attempts", [])),
                }
                for name in ("artifact_proof",) + TASKS
            },
            "stopped_at": candidate.get("stopped_at"),
            "release_ready": candidate.get("release_ready", False),
        }
    print(json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".")
    common.add_argument("--version", required=True)
    common.add_argument("--commit", required=True)
    common.add_argument("--gh", default=shutil.which("gh") or "gh")
    common.add_argument("--state", type=Path, required=True)
    common.add_argument("--test-host", help="explicit SSH command for an isolated systemd test host")
    common.add_argument("--remote-sudo", action="store_true", help="prefix remote commands with sudo -n")

    check = sub.add_parser("preflight", parents=[common])
    check.set_defaults(function=preflight)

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
    try:
        result = args.function(args)
        return result if isinstance(result, int) else 0
    except Exception as error:
        print(f"Pivot release flow stopped: {safe_error(error)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
