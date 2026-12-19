"""Run one real acceptance item on a fresh, explicitly marked systemd test host.

The host must be disposable and carry /etc/pivot2-acceptance/isolated. This
program never installs a Release, changes GitHub state, or selects a production
release source. It either installs the proven tag candidate for first-start
acceptance or temporarily replaces the updater with CandidateSource.
"""
import argparse
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import pwd
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
import uuid


MARKER = Path("/etc/pivot2-acceptance/isolated")
MARKER_DATA = b"pivot2-isolated-acceptance-v1\n"
UNIT = Path("/etc/systemd/system/pivot2-v1.service")
PROFILE = Path("/etc/pivot2-v1/release-profile.json")
UPDATE_ROOT = Path("/var/lib/pivot2-v1-updater")
ACCEPTANCE_BAD_PACKAGE = UPDATE_ROOT / "acceptance-bad-package.json"
UPDATER_PYTHON = Path("/opt/pivot2-v1-updater/runtime/bin/python")
UPDATER_UNIT = "pivot2-v1-updater.service"
ACCEPTANCE_UPDATER_UNIT = "pivot2-v1-acceptance-updater.service"
INGRESS_UNIT = "pivot2-acceptance-ingress.service"
SYSTEMCTL = "/usr/bin/systemctl"
SYSTEMD_RUN = "/usr/bin/systemd-run"
PYTHON = sys.executable
INGRESS_CODE = Path("/var/lib/pivot2-acceptance-ingress-code")
UPDATER_CODE = Path("/var/lib/pivot2-acceptance-updater-code")
INGRESS_RUNTIME = Path("/run/pivot-acceptance-ingress")
ACCEPTED_BUNDLE = Path("/etc/pivot2-v1/receipt/accepted")
RUN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "SYSTEMD_PAGER": "cat"}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def command(argv, *, timeout=1800, input_data=None):
    env = dict(RUN_ENV)
    result = subprocess.run(
        [str(item) for item in argv], input=input_data, capture_output=True, timeout=timeout, env=env,
        stdin=None if input_data is not None else subprocess.DEVNULL)
    if result.returncode:
        text = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(text[-500:] if text else f"command failed ({Path(str(argv[0])).name})")
    return result.stdout


def host_facts():
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "host must be Linux x86_64")
    glibc = ""
    try:
        out = subprocess.run(["/usr/bin/getconf", "GNU_LIBC_VERSION"], stdin=subprocess.DEVNULL,
                             capture_output=True, timeout=10, env=RUN_ENV)
        parts = out.stdout.decode("ascii", "replace").split()
        if out.returncode == 0 and len(parts) == 2 and parts[0] == "glibc":
            glibc = parts[1]
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", glibc):
        glibc = platform.libc_ver()[1]
    require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", glibc) is not None, "glibc version is unavailable")
    try:
        pid1 = Path("/proc/1/comm").read_text().strip()
    except OSError:
        pid1 = ""
    require(pid1 == "systemd" and Path("/run/systemd/system").is_dir(), "PID 1 is not systemd")
    out = subprocess.run([SYSTEMCTL, "--version"], stdin=subprocess.DEVNULL,
                         capture_output=True, timeout=10, env=RUN_ENV)
    line = out.stdout.decode("ascii", "replace").splitlines()[0] if out.stdout else ""
    match = re.match(r"systemd ([0-9]+(?:\.[0-9]+)?)", line)
    require(out.returncode == 0 and match is not None, "systemd version is unavailable")
    return {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "glibc": glibc,
            "pid1": pid1, "systemd": match.group(1)}


def isolated_fresh_host():
    require(os.geteuid() == 0, "the isolated runner must be launched by root")
    require(sys.version_info >= (3, 11), "the isolated host needs system Python 3.11 or newer")
    require(Path("/run/systemd/system").is_dir(), "a real systemd PID 1 is required")
    require(Path("/proc/1/comm").read_text().strip() == "systemd", "PID 1 is not systemd")
    info, parent = MARKER.lstat(), MARKER.parent.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_mode & 0o022 == 0
            and info.st_nlink == 1 and stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0
            and parent.st_mode & 0o022 == 0
            and MARKER.read_bytes() == MARKER_DATA, "isolated acceptance marker is missing or changed")
    occupied = [UNIT, Path("/etc/systemd/system") / UPDATER_UNIT, PROFILE,
                Path("/var/lib/pivot2-v1-updater"), Path("/var/lib/pivot2-v1-updater-private"),
                Path("/opt/pivot2-v1-updater"), Path("/usr/local/libexec/pivot2-v1"), INGRESS_CODE, UPDATER_CODE]
    require(not any(path.exists() or path.is_symlink() for path in occupied),
            "this test item requires a fresh isolated host with no existing Pivot installation")


def copy_owned(source, target, *, mode=0o600):
    source, target = Path(source), Path(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with source.open("rb") as incoming, target.open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
    target.chmod(mode)
    return target


def export_code(source, target, files, group, *, owner=0):
    source, target = Path(source), Path(target)
    require(not os.path.lexists(target), "service code directory already exists")
    target.mkdir(mode=0o750)
    os.chown(target, owner, group)
    target.chmod(0o750)
    for relative in files:
        parts = Path(relative).parts
        require(parts and all(part not in {"", ".", ".."} for part in parts), "unsafe service code path")
        src = source.joinpath(*parts)
        info = src.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "service code is not a regular file")
        parent = target
        for part in parts[:-1]:
            parent = parent / part
            if not parent.exists():
                parent.mkdir(mode=0o750)
                os.chown(parent, owner, group)
                parent.chmod(0o750)
        dst = parent / parts[-1]
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o440)
        with os.fdopen(fd, "wb") as outgoing, src.open("rb") as incoming:
            shutil.copyfileobj(incoming, outgoing)
        os.chown(dst, owner, group)
        dst.chmod(0o440)
    return target


def bundle_names(request, source):
    names = {path.name for path in Path(source).iterdir()}
    base = {"pivot-release.json", "pivot-release.jsonl", f"pivot-{request['version']}-linux-amd64-source.tar"}
    kind = request.get("kind")
    if kind == "foundation-only":
        require(names == base, "cold candidate bundle must contain exactly three files")
    elif kind == "normal":
        require(len(names) == 4 and base < names and len(names - base) == 1
                and re.fullmatch(r"[0-9a-f]{64}\.tar", next(iter(names - base))) is not None,
                "normal candidate bundle must contain exactly four files")
    else:
        raise RuntimeError("unknown candidate kind")
    require(all(Path(name).name == name for name in names), "invalid candidate filename")
    return names


def copy_bundle(source, target, expected, *, group=None, owner=0):
    source, target = Path(source), Path(target)
    source_names = {path.name for path in source.iterdir()}
    require(source_names == set(expected), "candidate bundle file set does not match its declared kind")
    gid = 0 if group is None else group
    target.mkdir(mode=0o750, parents=True, exist_ok=False)
    os.chown(target, owner, gid)
    target.chmod(0o750)
    for name in sorted(source_names):
        require(Path(name).name == name, "invalid candidate filename")
        info = (source / name).lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "candidate bundle contains a non-regular file")
        copied = copy_owned(source / name, target / name)
        os.chown(copied, owner, gid)
        os.chmod(copied, 0o640)
    return target


def installer(request, bootstrap, candidate, baseline=False):
    head = [PYTHON, "-I", "-B", bootstrap, "--mode", "intranet-http", "--origin", request["origin"]]
    tail = ["--root", request["root"], "--port", str(request["port"])]
    if baseline:
        flags = head + [
            "--version", request["baseline_version"], "--build-commit", request["baseline_commit"],
            "--build-tree", request["baseline_tree"], "--bootstrap-sha256", request["baseline_bootstrap_sha256"],
        ] + tail + ["--github-stable"]
    else:
        flags = head + [
            "--version", request["version"], "--build-commit", request["commit"],
            "--build-tree", request["tree"], "--bootstrap-sha256", request["bootstrap_sha256"],
            "--github-candidate", candidate, "--candidate-run-id", str(request["run_id"]),
        ] + tail
    command(flags, timeout=2400)


def ingress_start(code, request):
    ingress = pwd.getpwnam("pivot2-ingress")
    export_code(code, INGRESS_CODE, ("packaging/acceptance/test_ingress.py",), ingress.pw_gid)
    runtime = INGRESS_RUNTIME
    runtime.mkdir(mode=0o750, parents=True, exist_ok=True)
    password = secrets.token_urlsafe(32)
    auth = runtime / "auth"
    auth.write_bytes(password.encode("ascii"))
    os.chown(runtime, 0, ingress.pw_gid)
    runtime.chmod(0o750)
    os.chown(auth, 0, ingress.pw_gid)
    auth.chmod(0o640)
    command([
        SYSTEMD_RUN, "--unit=" + INGRESS_UNIT, "--collect",
        "--property=User=" + str(ingress.pw_uid), "--property=Group=" + str(ingress.pw_gid),
        "--property=SupplementaryGroups=pivot2", "--property=NoNewPrivileges=yes",
        "--property=ProtectSystem=strict", f"--property=ReadWritePaths={INGRESS_RUNTIME}",
        "--property=PrivateTmp=yes", "--property=WorkingDirectory=" + str(INGRESS_CODE),
        PYTHON, "-I", "-B", INGRESS_CODE / "packaging/acceptance/test_ingress.py",
        "--listen-port", str(request["ingress_port"]), "--origin", request["origin"],
        "--socket", "/run/pivot2-v1/owner.sock", "--auth-file", auth,
    ], timeout=60)
    wait(lambda: socket_ready(request["ingress_port"]), 45, "the acceptance owner ingress")
    return f"owner:{password}".encode("ascii")


def socket_ready(port):
    with socket.create_connection(("127.0.0.1", port), timeout=1):
        return True


def stop_unit(name):
    subprocess.run([SYSTEMCTL, "stop", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=90, stdin=subprocess.DEVNULL)


def request_http(port, origin, path, credentials=None, *, method="GET", body=None, headers=None,
                 timeout=30, maximum=4 * 1024 * 1024):
    authority = origin.split("://", 1)[1]
    outgoing = {"Host": authority, "Accept-Encoding": "identity", "Connection": "close"}
    if isinstance(credentials, tuple):
        credentials, outgoing["Cookie"] = credentials
    if credentials is not None:
        outgoing["Authorization"] = "Basic " + base64.b64encode(credentials).decode("ascii")
    if method not in ("GET", "HEAD"):
        outgoing["Origin"] = origin
    if body is not None:
        outgoing["Content-Type"] = "application/json"
        outgoing["Content-Length"] = str(len(body))
    outgoing.update(headers or {})
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(method, path, body=body, headers=outgoing)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read(maximum + 1)
    finally:
        connection.close()


def wait(predicate, timeout, label):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception as error:
            last = type(error).__name__
        time.sleep(1)
    raise RuntimeError(f"timed out waiting for {label}" + (f": {last}" if last else ""))


def page_build(port, origin, credentials, commit):
    status, _, page = request_http(port, origin, "/pivot2/", credentials, maximum=1024 * 1024)
    require(status == 200 and len(page) <= 1024 * 1024, "the owner page did not open")
    sources = re.findall(rb'<script[^>]+src="([^"]+\.js)"', page)
    require(0 < len(sources) <= 16, "the owner page does not reference its compiled startup script")
    for source in sources:
        decoded = source.decode("ascii")
        path = decoded if decoded.startswith("/pivot2/") else "/pivot2/" + decoded.lstrip("/")
        status, _, script = request_http(port, origin, path, credentials, maximum=64 * 1024 * 1024)
        if (status == 200 and len(script) <= 64 * 1024 * 1024
                and commit.encode("ascii") in script):
            return True
    return False


def wait_page(port, origin, credentials, commit):
    return wait(lambda: page_build(port, origin, credentials, commit), 180,
                "the selected Web build")


def draft_request(port, origin, credentials, action, payload, command_id=None):
    command_id = command_id or str(uuid.uuid4())
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    status, _, body = request_http(
        port, origin, "/pivot2/api/v1/user/capability-drafts/" + action, credentials,
        method="POST", body=raw, headers={"X-Pivot-Intent": "cloud", "X-Command-Id": command_id})
    require(status in (200, 201), f"private draft {action} was refused")
    return json.loads(body)


def store_marker(port, origin, credentials, name):
    command_id = str(uuid.uuid4())
    preview = draft_request(
        port, origin, credentials, "preview",
        {"kind": "tool", "name": name, "spec": {"summary": "isolated acceptance retained data"}}, command_id)
    draft_request(
        port, origin, credentials, "confirm",
        {"id": preview["id"], "sha256": preview["sha256"]}, command_id)
    return preview["sha256"]


def marker_present(port, origin, credentials, name, checksum):
    listed = draft_request(port, origin, credentials, "list", {})
    return any(item.get("name") == name and item.get("sha256") == checksum
               for item in listed.get("drafts", []))


def release_get(port, origin, credentials):
    status, _, body = request_http(port, origin, "/pivot2/api/v1/user/release-status", credentials)
    require(status == 200, "release status is unavailable")
    return json.loads(body)


def release_post(port, origin, credentials, action, payload):
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    status, _, body = request_http(
        port, origin, "/pivot2/api/v1/user/cloud/release/" + action, credentials,
        method="POST", body=raw, headers={"X-Pivot-Intent": "cloud"})
    require(status in (200, 202), f"release {action} was refused")
    return json.loads(body)


def install_acceptance_updater(code, bundle, request):
    run_id = request.get("run_id")
    require(type(run_id) is int and 0 < run_id < 2**53, "invalid approved run id")
    request_id = request.get("request_id")
    require(isinstance(request_id, str) and re.fullmatch(r"[0-9a-f]{64}", request_id),
            "invalid acceptance request id")
    updater = pwd.getpwnam("pivot2-updater")
    target = ACCEPTED_BUNDLE
    require(not target.exists(), "candidate receipt path already exists")
    require(not ACCEPTANCE_BAD_PACKAGE.exists(), "bad candidate evidence path already exists")
    files = ["packaging/acceptance/release_service.py", "packaging/acceptance/candidate_source.py",
             "pivot_cloud/__init__.py", "pivot_cloud/auth.py", "install/pivot.py"]
    files += [f"pivot_release_update/{path.name}"
              for path in sorted((Path(code) / "pivot_release_update").iterdir()) if path.suffix == ".py"]
    export_code(code, UPDATER_CODE, files, updater.pw_gid)
    copy_bundle(bundle, target, bundle_names(request, bundle), group=updater.pw_gid)
    profile = PROFILE.read_bytes()
    profile_sha = hashlib.sha256(profile).hexdigest()
    command([SYSTEMCTL, "stop", UPDATER_UNIT], timeout=90)
    socket = UPDATE_ROOT / "rpc/release.sock"
    wait(lambda: not socket.exists(), 45, "the stopped updater socket")
    command([
        SYSTEMD_RUN, "--unit=" + ACCEPTANCE_UPDATER_UNIT, "--collect",
        "--property=User=" + str(updater.pw_uid), "--property=Group=" + str(updater.pw_gid),
        "--property=SupplementaryGroups=pivot2", "--property=NoNewPrivileges=yes",
        "--property=ProtectSystem=strict", "--property=ProtectHome=true",
        "--property=PrivateTmp=yes", "--property=ReadWritePaths=" + str(UPDATE_ROOT),
        "--property=WorkingDirectory=" + str(UPDATER_CODE),
        *(["--property=LoadCredential=pivot-github:/etc/pivot2-github.token"]
          if Path("/etc/pivot2-github.token").exists() else []),
        f"--setenv=PIVOT_ACCEPTANCE_RUN_ID={run_id}",
        f"--setenv=PIVOT_ACCEPTANCE_REQUEST_ID={request_id}",
        f"--setenv=PIVOT_ACCEPTANCE_EVIDENCE={ACCEPTANCE_BAD_PACKAGE}",
        UPDATER_PYTHON, "-I", "-B", UPDATER_CODE / "packaging/acceptance/release_service.py",
        "--profile", PROFILE, "--profile-sha256", profile_sha,
        "--candidate", target, "--tag", request["tag"],
        "--commit", request["commit"], "--tree", request["tree"],
    ], timeout=60)
    wait(lambda: socket.exists(), 45, "the candidate updater RPC socket")
    return target


def restore_official_updater():
    stop_unit(ACCEPTANCE_UPDATER_UNIT)
    socket = UPDATE_ROOT / "rpc/release.sock"
    wait(lambda: not socket.exists(), 45, "the candidate updater socket cleanup")
    command([SYSTEMCTL, "start", UPDATER_UNIT], timeout=90)
    wait(lambda: socket.exists(), 45, "the official updater RPC socket")


def require_bad_package_evidence(request, update, expected_size, expected_sha, observed_size, observed_sha):
    try:
        descriptor = os.open(ACCEPTANCE_BAD_PACKAGE, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and not info.st_mode & 0o022 and 0 < info.st_size <= 8192,
                    "bad candidate evidence is not a protected regular file")
            raw = stream.read(8193)
    except OSError:
        raise RuntimeError("bad candidate failed before the updater read the package") from None
    try:
        evidence = json.loads(raw)
    except (UnicodeError, ValueError):
        raise RuntimeError("bad candidate evidence is unreadable") from None
    expected = {
        "schema": "pivot-bad-candidate-v1",
        "request_id": request["request_id"],
        "run_id": request["run_id"],
        "tag": request["tag"],
        "commit": request["commit"],
        "tree": request["tree"],
        "artifact": update.name,
        "expected_size": expected_size,
        "observed_size": observed_size,
        "expected_sha256": expected_sha,
        "observed_sha256": observed_sha,
    }
    require(evidence == expected, "bad candidate evidence does not belong to this run, task and artifact")


def pair_owner(request, credentials):
    """Only on the disposable host. Old foundations have no Pivot owner session."""
    port, origin = request["ingress_port"], request["origin"]
    status, _, page = request_http(port, origin, "/pivot2/", credentials)
    require(status == 200, "missing startup page")
    if b'name="pivot-owner-access" content="1"' not in page:
        return credentials
    status, _, _ = request_http(port, origin, "/pivot2/api/v1/user/snapshot", credentials)
    require(status == 401, "owner data was accessible before pairing")
    base = Path(request["root"])
    service = pwd.getpwnam("pivot2")
    result = subprocess.run(
        [base / "runtime/bin/python", "-I", "-B", base / "app/pivot_cloud/access.py",
         "code", "--state", base / "state"], user=service.pw_uid, group=service.pw_gid, extra_groups=[],
        cwd="/", env=RUN_ENV, capture_output=True, stdin=subprocess.DEVNULL, timeout=10)
    require(result.returncode == 0, "could not obtain the local test owner code")
    code = result.stdout.strip().split()[-1].decode("ascii")
    body = json.dumps({"action": "skip", "risk": "understood", "code": code}).encode()
    status, headers, _ = request_http(port, origin, "/pivot2/access", credentials, method="POST",
                                      headers={"X-Pivot-Intent": "access"}, body=body)
    cookie = next((value for key, value in headers.items() if key.lower() == "set-cookie"), "").split(";")[0]
    require(status == 200 and re.fullmatch(r"pivot_owner=[a-zA-Z0-9_-]{43}", cookie),
            "the disposable owner was not paired")
    paired = credentials, cookie
    status, _, _ = request_http(port, origin, "/pivot2/access/check", paired)
    require(status == 204, "the test ingress lost the owner cookie")
    return paired


def install_task(request, code, bundle, bootstrap):
    isolated_fresh_host()
    installer(request, bootstrap, bundle)
    if request.get("kind") == "foundation-only":
        require(not UPDATE_ROOT.exists() and not (Path("/etc/systemd/system") / UPDATER_UNIT).exists()
                and not Path("/opt/pivot2-v1-updater").exists(),
                "cold candidate registered a formal update slot")
    try:
        credentials = ingress_start(code, request)
        require(wait_page(request["ingress_port"], request["origin"], credentials, request["commit"]),
                "fresh candidate did not load its compiled Web build")
        pair_owner(request, credentials)
        unauth, _, _ = request_http(request["ingress_port"], request["origin"], "/pivot2/")
        require(unauth == 401, "the isolated owner ingress did not reject an unauthenticated browser")
        return {"status": "passed", "detail": "fresh install, systemd start and compiled page passed"}
    finally:
        stop_unit(INGRESS_UNIT)


def baseline_and_marker(request, code, baseline_bootstrap):
    isolated_fresh_host()
    installer(request, baseline_bootstrap, None, baseline=True)
    credentials = ingress_start(code, request)
    require(wait_page(request["ingress_port"], request["origin"], credentials, request["baseline_commit"]),
            "current stable did not load its compiled page")
    credentials = pair_owner(request, credentials)
    name = "acceptance-marker-" + request["request_id"][:16]
    checksum = store_marker(request["ingress_port"], request["origin"], credentials, name)
    state = release_get(request["ingress_port"], request["origin"], credentials)
    require(state.get("current", {}).get("build_id") == request["baseline_commit"],
            "baseline stable did not report its accepted build")
    return credentials, name, checksum


def update_task(request, code, bundle, baseline_bootstrap, *, corrupt=False):
    try:
        credentials, name, checksum = baseline_and_marker(request, code, baseline_bootstrap)
        accepted = install_acceptance_updater(code, bundle, request)
        state = wait(
            lambda: (value := release_get(request["ingress_port"], request["origin"], credentials))
            and (value if value.get("state") == "available" else None), 180, "candidate discovery")
        require(state.get("target", {}).get("build_id") == request["commit"],
                "candidate updater did not expose the expected build")
        checked = release_post(request["ingress_port"], request["origin"], credentials, "check", {})
        confirmation = checked.get("confirmation")
        require(isinstance(confirmation, str) and len(confirmation) >= 16, "candidate did not return a one-use confirmation")
        expected_size = expected_sha = observed_size = observed_sha = None
        if corrupt:
            update = next(path for path in accepted.iterdir() if path.suffix == ".tar"
                          and path.name != f"pivot-{request['version']}-linux-amd64-source.tar")
            expected_size = update.stat().st_size
            expected_sha = update.name[:-4]
            raw = bytearray(update.read_bytes())
            raw[0] ^= 0x01
            update.write_bytes(raw)
            observed_size = len(raw)
            observed_sha = hashlib.sha256(raw).hexdigest()
        release_post(request["ingress_port"], request["origin"], credentials, "confirm", {"confirmation": confirmation})
        def finished():
            value = release_get(request["ingress_port"], request["origin"], credentials)
            phase = value.get("operation", {}).get("phase")
            return value if phase in {"installed", "failed", "rolled_back", "uncertain"} else None

        terminal = wait(finished, 900, "candidate update result")
        phase = terminal["operation"]["phase"]
        current = terminal.get("current", {}).get("build_id")
        require(marker_present(request["ingress_port"], request["origin"], credentials, name, checksum),
                "owner data did not survive the update attempt")
        if corrupt:
            require(phase in {"failed", "rolled_back"} and current == request["baseline_commit"],
                    "corrupt candidate was not rejected while preserving the previous build")
            require_bad_package_evidence(
                request, update, expected_size, expected_sha, observed_size, observed_sha)
            restore_official_updater()
            require(wait_page(request["ingress_port"], request["origin"], credentials, request["baseline_commit"]),
                    "the previous page was not usable after rejecting the candidate")
            return {"status": "passed",
                    "detail": "corrupt candidate rejected; previous URL, build and data remained available"}
        require(phase == "installed" and current == request["commit"],
                "the valid candidate did not finish at the original URL")
        restore_official_updater()
        require(wait_page(request["ingress_port"], request["origin"], credentials, request["commit"]),
                "the updated page did not load the candidate build")
        return {"status": "passed",
                "detail": "same URL switched to candidate; build and owner data retained"}
    finally:
        stop_unit(ACCEPTANCE_UPDATER_UNIT)
        stop_unit(INGRESS_UNIT)


def run(request):
    require(request["schema"] == "pivot-isolated-acceptance-v1", "unsupported request schema")
    require(request.get("kind") in {"normal", "foundation-only"}, "unknown candidate kind")
    require(type(request.get("run_id")) is int and request["run_id"] > 0, "invalid approved run id")
    require(isinstance(request.get("request_id"), str) and re.fullmatch(r"[0-9a-f]{64}", request["request_id"]),
            "invalid acceptance request id")
    task = request.get("task")
    require(task in {"fresh", "update", "bad"}, "unknown acceptance task")
    if request["kind"] == "foundation-only":
        require(task == "fresh", "cold candidate only runs fresh install")
    code, bundle = Path(request["code"]), Path(request["bundle"])
    require(code.is_dir() and bundle.is_dir(), "isolated code or candidate directory is absent")
    names = bundle_names(request, bundle)
    bundle = copy_bundle(bundle, Path("/var/lib/pivot2-acceptance/proven-candidate"), names)
    bootstrap = copy_owned(code / "install/pivot.py", Path("/var/lib/pivot2-acceptance/pivot.py"))
    require(hashlib.sha256(bootstrap.read_bytes()).hexdigest() == request["bootstrap_sha256"],
            "candidate bootstrap does not match the approved digest")
    if task == "fresh":
        return install_task(request, code, bundle, bootstrap)
    baseline = copy_owned(Path(request["baseline_bootstrap"]),
                          Path("/var/lib/pivot2-acceptance/baseline-pivot.py"))
    require(hashlib.sha256(baseline.read_bytes()).hexdigest() == request["baseline_bootstrap_sha256"],
            "baseline bootstrap does not match the approved digest")
    if task == "update":
        return update_task(request, code, bundle, baseline)
    return update_task(request, code, bundle, baseline, corrupt=task == "bad")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--request", type=Path, required=True)
    args = parser.parse_args()
    facts = request_id = None
    try:
        request = json.loads(args.request.read_bytes())
        if isinstance(request, dict) and isinstance(request.get("request_id"), str):
            request_id = request["request_id"]
        facts = host_facts()
        result = run(request)
        result = dict(result, host_facts=facts, request_id=request_id)
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        result = {"status": "failed", "error": str(exc)[:500]}
        if request_id is not None: result["request_id"] = request_id
        if facts is not None: result["host_facts"] = facts
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
