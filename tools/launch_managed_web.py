"""Boot a selected signed Linux Web build from a trusted foundation.

Use the independently provisioned venv and python -I -B. Infrastructure,
database migration, service-manager registration and switching are separate.
Without --serve-profile this is an offline validation, with no payload import.
"""

import argparse
import fcntl
import hashlib
import importlib
import json
import os
import re
import socket
import stat
import sys
import types
from contextlib import contextmanager
from pathlib import Path

FOUNDATION = Path(__file__).resolve().parents[1]
FOUNDATION_RESOURCES = (
    "agent/SYSTEM.md",
    "agent/rules/routing.md",
    "agent/rules/safety.md",
    "migrations/env.py",
    "migrations/script.py.mako",
    "migrations/versions/0001_initial_9_tables.py",
    "migrations/versions/0002_jobs_available_at.py",
    "pivot_worker/__init__.py",
    "pivot_worker/__main__.py",
    "pivot_worker/attachments.py",
    "pivot_worker/cli.py",
    "pivot_worker/config.py",
    "pivot_worker/executors.py",
    "pivot_worker/guardrails.py",
    "pivot_worker/host.py",
    "pivot_worker/procguard.py",
    "pivot_worker/protocol.py",
    "pivot_worker/terminal.py",
    "pivot_worker/watchdog.py",
    "pivot_worker/workspace.py",
    "plugins/code-change/plugin.yaml",
    "plugins/code-change/skills/code-change/SKILL.md",
    "plugins/external-publish/plugin.yaml",
    "plugins/external-publish/skills/external-publish/SKILL.md",
    "plugins/ide-review-sync/plugin.yaml",
    "plugins/ide-review-sync/run.sh",
    "plugins/research/plugin.yaml",
    "plugins/research/skills/research/SKILL.md",
    "alembic.ini",
)
ROOT_PACKAGES = ("pivot_app", "pivot_ai", "pivot_ledger", "pivot_loop", "pivot_tools", "pivot_im")
PKG = "_pivot_trusted_foundation"
PORTS = {83, 3425, 3430, 3645, 5432, 8441, 8442, 13426, 18771, 52188}
# Non-secret placeholder documented in docs/m1-loop-verification.md for an
# anonymous local Magpie gateway. The dedicated loopback gateway needs no real
# credential, but the runner requires a non-empty key to allow a live call.
LOOPBACK_MODEL_API_KEY = "pivot-local-loopback"


def foundation():
    """Load sibling code only, from the operator's trusted launcher directory."""
    package = types.ModuleType(PKG)
    package.__path__ = [str(Path(__file__).resolve().parent)]
    sys.modules[PKG] = package
    return importlib.import_module(PKG + ".stage_release")


def activation_module():
    return importlib.import_module((__package__ or PKG) + ".activation_receipt")


def switch_module():
    return importlib.import_module((__package__ or PKG) + ".frontend_switch")


def read_private(path, limit, source):
    source.private_root(path.parent)
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as file:
        info = os.fstat(file.fileno())
        source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                       and not info.st_mode & 0o077 and info.st_nlink == 1 and info.st_size <= limit,
                       "Not a private provisioning file")
        data = file.read(limit + 1)
        source.require(0 < len(data) <= limit, "Invalid provisioning file length")
        return data


def exactly_signed(payload, files, limit, source):
    expected = set(files)
    branches = {Path(name).parent for name in files}
    branches |= {parent for path in branches for parent in path.parents}
    remaining = limit
    for root, dirs, names in os.walk(payload, followlinks=False):
        for name in dirs + names:
            path = Path(root, name)
            relative = path.relative_to(payload)
            info = path.lstat()
            source.require(info.st_uid == os.getuid() and not info.st_mode & 0o022,
                           "Untrusted payload ownership or permissions")
            if name in dirs:
                source.require(stat.S_ISDIR(info.st_mode) and relative in branches and name != "__pycache__",
                               "Unexpected payload directory")
                continue
            key = relative.as_posix()
            source.require(key in expected and stat.S_ISREG(info.st_mode)
                           and info.st_nlink == 1 and info.st_size <= remaining and path.suffix not in {".pyc", ".pyo"},
                           "Unexpected payload file")
            with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as file:
                source.require(hashlib.file_digest(file, "sha256").hexdigest() == files[key],
                               "Payload digest mismatch")
            expected.remove(key)
            remaining -= info.st_size
    source.require(not expected, "Payload files are missing")


def selected(source, directory, public_key, receipt_hash, base_hash, *, activated=None):
    source.require(sys.platform == "linux" and os.uname().machine == "x86_64", "Expected Linux x86_64")
    active = source.private_root(directory)
    source.require(re.fullmatch(r"inactive-[A-Za-z0-9_-]{1,64}", active.name), "Select a completed staging directory")
    payload = source.private_root(active / "payload")
    raw = read_private(active / "feed.json", source.MAX_FEED, source)
    source.require(hashlib.sha256(raw).hexdigest() == receipt_hash, "Selected release receipt differs")
    source.require(type(public_key) is bytes and len(public_key) == 32 and any(public_key),
                   "Invalid release public key")
    if activated is None:
        manifest = source.verify_feed(raw, public_key)
    else:
        manifest = source._authenticate(raw, public_key)
        source.require(all(activated[k] == manifest[k] for k in ("version", "sequence", "build_id"))
                       and activated["feed_sha256"] == receipt_hash,
                       "Selected release is not the activated build")
    files = manifest["files"]
    source.require({f"{name}/__init__.py" for name in ROOT_PACKAGES} <= files.keys()
                   and not any(name.startswith("plugins/") for name in files)
                   and any(name.startswith("frontend/dist/assets/") and name.endswith(".js") for name in files),
                   "Incomplete Web build")
    exactly_signed(payload, files, manifest["archive_size"], source)
    basis = (payload / "pivot_app/release_base.json").read_bytes()
    expected = json.dumps({"v": 1, "base_sha256": base_hash}, sort_keys=True, separators=(",", ":")).encode()
    source.require(basis == expected, "Release is incompatible with the provisioned foundation")
    if activated is None:
        source.valid_now(manifest)
    return payload, manifest


def check_foundation(source):
    for name in FOUNDATION_RESOURCES:
        file = FOUNDATION / name
        source.require(file.resolve(strict=True) == file and file.is_file()
                       and not file.stat().st_mode & 0o022, "Trusted foundation resources are incomplete")


def provision(source, profile, payload, *, activated_profile=None):
    """Read instance-local runtime settings; never use AppSettings.from_env."""
    check_foundation(source)
    profile = Path(profile).absolute()
    state = source.private_root(profile.parent)
    identity = re.fullmatch(r"instance-([0-9a-f]{24})", state.name)
    # The instance state must never live inside the served payload (or vice
    # versa); sibling version slots under the same private home are fine.
    source.require(identity is not None and not (state.is_relative_to(payload) or
                   payload.is_relative_to(state)), "Use a separate first-install instance directory")
    raw = read_private(profile, 4096, source)
    conf = json.loads(raw,
                      object_pairs_hook=source.unique_object, parse_constant=source.invalid_constant)
    fields = {"profile", "http_port", "db_port", "magpie_port", "magpie_web_port", "db_password", "admin_token"}
    if activated_profile is not None:
        # Callers may only supply this binding from activation_receipt.inspect.
        # It also prevents changes between inspection and the actual load.
        source.require(activated_profile == (profile, hashlib.sha256(raw).hexdigest()),
                       "Activated instance profile changed")
    source.require(type(conf) is dict and (conf.keys() == fields or
                   (activated_profile is not None and conf.keys() == fields - {"profile"})),
                   "Invalid instance profile fields or missing activation binding")
    source.require(profile == state / "web.json" and conf.get("profile", str(profile)) == str(profile),
                   "Instance profile path differs from original provisioning")
    ports = [conf[k] for k in ("http_port", "db_port", "magpie_port", "magpie_web_port")]
    source.require(all(source.positive(n, 65535) and n >= 1024 and n not in PORTS for n in ports)
                   and len(set(ports)) == 4, "Use distinct non-reserved loopback ports")
    source.require(all(type(conf[k]) is str and re.fullmatch(r"[a-f0-9]{48,128}", conf[k])
                       for k in ("db_password", "admin_token")), "Invalid private instance authorization")
    for data in (state / "artifacts", state / "attachments"):
        if os.path.lexists(data):
            source.private_root(data)
    name = "pivot_" + identity[1]
    return state, dict(
        root_dir=FOUNDATION,
        worker_package_root=FOUNDATION,
        database_url=f"postgresql+psycopg://{name}:{conf['db_password']}@127.0.0.1:{ports[1]}/{name}",
        model_gateway_url=f"http://127.0.0.1:{ports[2]}",
        admin_token=conf["admin_token"],
        model_api_key=LOOPBACK_MODEL_API_KEY,
        router_model="",
        use_fake_router=False,
        model_console_mode="same-origin",
        model_console_backend=f"http://127.0.0.1:{ports[3]}",
        plugin_paths=(),
        artifacts_dir=state / "artifacts",
        attachments_dir=state / "attachments",
        host="127.0.0.1",
        port=ports[0],
    )


def create_service(source, payload, manifest, active, pin, feed_digest, settings):
    # Resolve framework/monitor from the already provisioned venv/foundation,
    # never the release slot or current working directory.
    from fastapi.staticfiles import StaticFiles

    monitor = importlib.import_module(PKG + ".release_monitor")
    source.require(not any(n.partition(".")[0] in ROOT_PACKAGES for n in sys.modules),
                   "Expected a fresh managed Web process")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(payload))
    entry = importlib.import_module("pivot_app.main")
    source.require(Path(entry.__file__) == payload / "pivot_app/main.py", "Selected Web entry not loaded")
    watcher = monitor.ReleaseMonitor(active_directory=active, public_key=pin,
                                     feed_sha256=feed_digest, build_id=manifest["build_id"])
    cfg = entry.AppSettings(**settings)
    app = entry.create_app(cfg, release_monitor=watcher)

    @app.middleware("http")
    async def web_prefix(request, call_next):
        if request.scope["path"].startswith("/pivot2/api/"):
            request.scope["path"] = request.scope["path"][len("/pivot2"):]
        return await call_next(request)

    app.mount("/pivot2", StaticFiles(directory=payload / "frontend/dist", html=True))
    return app


@contextmanager
def web_listener(port, fd):
    with (socket.socket() if fd is None else socket.socket(fileno=fd)) as listener:
        if fd is None:
            # Allow restart after the previous listener closed (TIME_WAIT).
            # This is not SO_REUSEPORT: a second active listener is still rejected.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
            listener.listen(128)
        if listener.family != socket.AF_INET or listener.getsockname() != ("127.0.0.1", port) or \
                not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
            raise OSError("Expected the reserved instance listener")
        yield listener


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selected", type=Path, required=True)
    parser.add_argument("--public-key", required=True, help="Independently provisioned Ed25519 public key")
    parser.add_argument("--feed-sha256", required=True, help="Receipt digest of the selected build")
    parser.add_argument("--base-sha256", required=True, help="Trusted runtime foundation identity")
    parser.add_argument("--serve-profile", type=Path, help="Private profile for a separate provisioned instance")
    parser.add_argument("--listener-fd", type=int, help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume-activated", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--switch-fds", nargs=2, type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.exit(2, "Start the trusted launcher with python -I -B\n")
    source = foundation()
    try:
        source.require(all(source.HEX.fullmatch(s) for s in (args.public_key, args.feed_sha256, args.base_sha256)),
                       "Invalid key or expected digest")
        pin = bytes.fromhex(args.public_key)
        active = None
        activated_profile = None
        if args.resume_activated or args.switch_fds:
            source.require(args.serve_profile is not None and args.listener_fd is not None,
                           "Use the first-install controller to resume")
            receipt = activation_module()
            home = args.serve_profile.absolute().parent.parent
            launcher = sys.modules[__name__]
            ticket = switch_module().read_ticket(source, args.switch_fds[0]) if args.switch_fds else None
            record, profile, slot = receipt.inspect(launcher, source, home, pin, args.base_sha256, ticket=ticket)
            source.require(profile == args.serve_profile and slot == args.selected
                           and record["feed_sha256"] == args.feed_sha256, "Active paths or receipt differ")
            activated_profile = (profile, record["profile_sha256"])
            if args.resume_activated:
                active = record
        elif args.serve_profile is not None:
            home = args.serve_profile.absolute().parent.parent
            source.require(not os.path.lexists(home / "active.json"), "Use the controller for activated instances")
        payload, manifest = selected(source, args.selected, pin, args.feed_sha256, args.base_sha256, activated=active)
        if args.serve_profile is None:
            source.require(args.listener_fd is None, "No listener needed for offline verification")
            print(json.dumps({"state": "verified", "version": manifest["version"], "build_id": manifest["build_id"]}))
            return
        source.require(os.geteuid() != 0, "Run the first boot as an unprivileged instance owner")
        import uvicorn

        state, settings = provision(source, args.serve_profile, payload, activated_profile=activated_profile)
        lock = os.open(state / "web.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(lock)
            source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                           and not info.st_mode & 0o077, "Invalid service lock")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Reserve the exact loopback listener before creating the app; an
            # occupied port must not allow startup recovery to touch the DB.
            with web_listener(settings["port"], args.listener_fd) as listener:
                web = create_service(source, payload, manifest, payload.parent, pin, args.feed_sha256, settings)
                if args.switch_fds:
                    source.require(all(manifest[k] == record[k] for k in ("version", "sequence", "build_id")),
                                   "Running build differs from pending switch")
                    reply = args.switch_fds[1]
                    source.require(stat.S_ISFIFO(os.fstat(reply).st_mode), "Missing runtime proof channel")
                    os.write(reply, switch_module().proof(ticket, os.getpid(), record))
                    os.close(reply)
                server = uvicorn.Server(uvicorn.Config(web, host="127.0.0.1", port=settings["port"], workers=1))
                server.run(sockets=[listener])
        finally:
            os.close(lock)
    except source.Mismatch as error:
        parser.exit(2, f"{error}\n")
    except (OSError, ValueError, TypeError, ImportError, RecursionError):
        parser.exit(2, "Could not validate or start the selected release\n")


if __name__ == "__main__":
    main()
