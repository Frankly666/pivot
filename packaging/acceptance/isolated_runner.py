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
UPDATER_PYTHON = Path("/opt/pivot2-v1-updater/runtime/bin/python")
UPDATER_UNIT = "pivot2-v1-updater.service"
ACCEPTANCE_UPDATER_UNIT = "pivot2-v1-acceptance-updater.service"
INGRESS_UNIT = "pivot2-acceptance-ingress.service"
SYSTEMCTL = "/usr/bin/systemctl"
SYSTEMD_RUN = "/usr/bin/systemd-run"
PYTHON = "/usr/bin/python3"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def command(argv, *, timeout=1800, input_data=None):
    result = subprocess.run(
        [str(item) for item in argv], input=input_data, capture_output=True, timeout=timeout,
        stdin=None if input_data is not None else subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "SYSTEMD_PAGER": "cat"},
    )
    if result.returncode:
        text = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise RuntimeError(text[-500:] if text else f"command failed ({Path(str(argv[0])).name})")
    return result.stdout


def isolated_fresh_host():
    require(os.geteuid() == 0, "the isolated runner must be launched by root")
    require(sys.version_info >= (3, 11), "the isolated host needs system Python 3.11 or newer")
    require(Path("/run/systemd/system").is_dir(), "a real systemd PID 1 is required")
    require(Path("/proc/1/comm").read_text().strip() == "systemd", "PID 1 is not systemd")
    info = MARKER.lstat()
    parent = MARKER.parent.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_mode & 0o022 == 0
            and info.st_nlink == 1 and stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0
            and parent.st_mode & 0o022 == 0
            and MARKER.read_bytes() == MARKER_DATA, "isolated acceptance marker is missing or changed")
    occupied = [UNIT, Path("/etc/systemd/system") / UPDATER_UNIT, PROFILE,
                Path("/var/lib/pivot2-v1-updater"), Path("/usr/local/libexec/pivot2-v1")]
    require(not any(path.exists() or path.is_symlink() for path in occupied),
            "this test item requires a fresh isolated host with no existing Pivot installation")


def copy_owned(source, target, *, mode=0o600):
    source, target = Path(source), Path(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with source.open("rb") as incoming, target.open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
    target.chmod(mode)
    return target


def copy_bundle(source, target, *, group=None):
    source, target = Path(source), Path(target)
    source_names = {path.name for path in source.iterdir()}
    require(len(source_names) == 4, "candidate bundle must contain exactly four regular files")
    target.mkdir(mode=0o750, parents=True, exist_ok=False)
    os.chown(target, 0, 0 if group is None else group)
    for name in sorted(source_names):
        require(Path(name).name == name, "invalid candidate filename")
        info = (source / name).lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                "candidate bundle contains a non-regular file")
        copied = copy_owned(source / name, target / name)
        os.chown(copied, 0, 0 if group is None else group)
        os.chmod(copied, 0o640)
    return target


def installer(request, bootstrap, candidate, baseline=False):
    if baseline:
        flags = [
            PYTHON, "-I", "-B", bootstrap,
            "--mode", "intranet-http", "--origin", request["origin"],
            "--version", request["baseline_version"], "--build-commit", request["baseline_commit"],
            "--build-tree", request["baseline_tree"],
            "--bootstrap-sha256", request["baseline_bootstrap_sha256"],
            "--root", request["root"], "--port", str(request["port"]), "--github-stable",
        ]
    else:
        flags = [
            PYTHON, "-I", "-B", bootstrap,
            "--mode", "intranet-http", "--origin", request["origin"],
            "--version", request["version"], "--build-commit", request["commit"],
            "--build-tree", request["tree"], "--bootstrap-sha256", request["bootstrap_sha256"],
            "--root", request["root"], "--port", str(request["port"]),
            "--github-candidate", candidate,
        ]
    host_check = flags + ["--check-host"]
    command(host_check)
    command(flags, timeout=2400)


def ingress_start(code, request):
    ingress = pwd.getpwnam("pivot2-ingress")
    runtime = Path("/run/pivot-acceptance-ingress")
    runtime.mkdir(mode=0o750, parents=True, exist_ok=True)
    password = secrets.token_urlsafe(32)
    auth = runtime / "auth"
    auth.write_bytes(password.encode("ascii"))
    os.chown(runtime, 0, ingress.pw_gid)
    os.chown(auth, 0, ingress.pw_gid)
    auth.chmod(0o640)
    command([
        SYSTEMD_RUN, "--unit=" + INGRESS_UNIT, "--collect",
        "--property=User=" + str(ingress.pw_uid), "--property=Group=" + str(ingress.pw_gid),
        "--property=SupplementaryGroups=pivot2", "--property=NoNewPrivileges=yes",
        "--property=ProtectSystem=strict", "--property=ReadWritePaths=/run/pivot-acceptance-ingress",
        "--property=PrivateTmp=yes",
        PYTHON, "-I", "-B", Path(code) / "packaging/acceptance/test_ingress.py",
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
        method="POST", body=raw,
        headers={"X-Pivot-Intent": "cloud", "X-Command-Id": command_id},
    )
    require(status in (200, 201), f"private draft {action} was refused")
    return json.loads(body)


def store_marker(port, origin, credentials, name):
    command_id = str(uuid.uuid4())
    preview = draft_request(
        port, origin, credentials, "preview",
        {"kind": "tool", "name": name, "spec": {"summary": "isolated acceptance retained data"}},
        command_id,
    )
    draft_request(
        port, origin, credentials, "confirm",
        {"id": preview["id"], "sha256": preview["sha256"]}, command_id,
    )
    return preview["sha256"]


def marker_present(port, origin, credentials, name, checksum):
    listed = draft_request(port, origin, credentials, "list", {})
    return any(item.get("name") == name and item.get("sha256") == checksum
               for item in listed.get("drafts", []))


def release_get(port, origin, credentials):
    status, _, body = request_http(
        port, origin, "/pivot2/api/v1/user/release-status", credentials)
    require(status == 200, "release status is unavailable")
    return json.loads(body)


def release_post(port, origin, credentials, action, payload):
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    status, _, body = request_http(
        port, origin, "/pivot2/api/v1/user/cloud/release/" + action, credentials,
        method="POST", body=raw, headers={"X-Pivot-Intent": "cloud"},
    )
    require(status in (200, 202), f"release {action} was refused")
    return json.loads(body)


def install_acceptance_updater(code, bundle, request):
    updater = pwd.getpwnam("pivot2-updater")
    target = Path("/etc/pivot2-v1/receipt/accepted")
    require(not target.exists(), "candidate receipt path already exists")
    copy_bundle(bundle, target, group=updater.pw_gid)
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
        "--property=WorkingDirectory=" + str(code),
        UPDATER_PYTHON, "-I", "-B", Path(code) / "packaging/acceptance/release_service.py",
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


def install_task(request, code, bundle, bootstrap):
    isolated_fresh_host()
    installer(request, bootstrap, bundle)
    try:
        credentials = ingress_start(code, request)
        require(wait_page(request["ingress_port"], request["origin"], credentials,
                          request["commit"]),
                "fresh candidate did not load its compiled Web build")
        unauth, _, _ = request_http(request["ingress_port"], request["origin"], "/pivot2/")
        require(unauth == 401, "the isolated owner ingress did not reject an unauthenticated browser")
        return {"status": "passed", "detail": "fresh install, systemd start and compiled page passed"}
    finally:
        stop_unit(INGRESS_UNIT)


def baseline_and_marker(request, code, baseline_bootstrap):
    isolated_fresh_host()
    installer(request, baseline_bootstrap, None, baseline=True)
    credentials = ingress_start(code, request)
    require(wait_page(request["ingress_port"], request["origin"], credentials,
                      request["baseline_commit"]),
            "current stable did not load its compiled page")
    name = "acceptance-marker-" + request["request_id"][:16]
    checksum = store_marker(request["ingress_port"], request["origin"], credentials, name)
    state = release_get(request["ingress_port"], request["origin"], credentials)
    require(state.get("current", {}).get("build_id") == request["baseline_commit"],
            "baseline stable did not report its accepted build")
    return credentials, name, checksum


def update_task(request, code, bundle, baseline_bootstrap, *, corrupt=False):
    try:
        credentials, name, checksum = baseline_and_marker(request, code, baseline_bootstrap)
        candidate = copy_bundle(bundle, Path("/var/lib/pivot2-acceptance/candidate-copy"))
        install_acceptance_updater(code, candidate, request)
        state = wait(
            lambda: (value := release_get(request["ingress_port"], request["origin"], credentials))
            and (value if value.get("state") == "available" else None),
            180, "candidate discovery",
        )
        require(state.get("target", {}).get("build_id") == request["commit"],
                "candidate updater did not expose the expected build")
        checked = release_post(
            request["ingress_port"], request["origin"], credentials, "check", {})
        confirmation = checked.get("confirmation")
        require(isinstance(confirmation, str) and len(confirmation) >= 16,
                "candidate did not return a one-use confirmation")
        if corrupt:
            update = next(path for path in candidate.iterdir() if path.suffix == ".tar"
                          and path.name != f"pivot-{request['version']}-linux-amd64-source.tar")
            raw = bytearray(update.read_bytes())
            raw[0] ^= 0x01
            update.write_bytes(raw)
        release_post(request["ingress_port"], request["origin"], credentials, "confirm",
                     {"confirmation": confirmation})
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
            restore_official_updater()
            require(wait_page(request["ingress_port"], request["origin"], credentials,
                              request["baseline_commit"]),
                    "the previous page was not usable after rejecting the candidate")
            return {"status": "passed",
                    "detail": "corrupt candidate rejected; previous URL, build and data remained available"}
        require(phase == "installed" and current == request["commit"],
                "the valid candidate did not finish at the original URL")
        restore_official_updater()
        require(wait_page(request["ingress_port"], request["origin"], credentials,
                          request["commit"]),
                "the updated page did not load the candidate build")
        return {"status": "passed",
                "detail": "same URL switched to candidate; build and owner data retained"}
    finally:
        stop_unit(ACCEPTANCE_UPDATER_UNIT)
        stop_unit(INGRESS_UNIT)


def run(request):
    require(request["schema"] == "pivot-isolated-acceptance-v1", "unsupported request schema")
    code, bundle = Path(request["code"]), Path(request["bundle"])
    require(code.is_dir() and bundle.is_dir(), "isolated code or candidate directory is absent")
    bundle = copy_bundle(bundle, Path("/var/lib/pivot2-acceptance/proven-candidate"))
    bootstrap = copy_owned(code / "install/pivot.py", Path("/var/lib/pivot2-acceptance/pivot.py"))
    require(hashlib.sha256(bootstrap.read_bytes()).hexdigest() == request["bootstrap_sha256"],
            "candidate bootstrap does not match the approved digest")
    task = request["task"]
    if task == "fresh":
        return install_task(request, code, bundle, bootstrap)
    baseline = copy_owned(Path(request["baseline_bootstrap"]),
                          Path("/var/lib/pivot2-acceptance/baseline-pivot.py"))
    require(hashlib.sha256(baseline.read_bytes()).hexdigest() == request["baseline_bootstrap_sha256"],
            "baseline bootstrap does not match the approved digest")
    if task == "update":
        return update_task(request, code, bundle, baseline)
    if task == "bad":
        return update_task(request, code, bundle, baseline, corrupt=True)
    raise RuntimeError("unknown acceptance task")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--request", type=Path, required=True)
    args = parser.parse_args()
    try:
        request = json.loads(args.request.read_bytes())
        result = run(request)
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)[:500]},
                         sort_keys=True, separators=(",", ":")))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
