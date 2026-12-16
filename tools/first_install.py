"""Prepare a new Linux instance and supervise its PostgreSQL and Web children.

Run this trusted script with the provisioned Python environment and -I -B.
The stable release key and runtime foundation pin come from the maintainer,
not from a response from the release channel or a user's model credentials.
"""

import argparse
import contextlib
import hashlib
import http.client
import importlib
import json
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time
import types
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

FOUNDATION = Path(__file__).resolve().parents[1]
DEADLINE = 20
SAFE_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}


def load_foundation():
    base = types.ModuleType("_pivot_installer")
    base.__path__ = [str(FOUNDATION / "tools")]
    sys.modules[base.__name__] = base
    return importlib.import_module(base.__name__ + ".launch_managed_web")


def ingress(value, source):
    url = urlsplit(value)
    host = url.hostname
    # This is a provisioner's identified internal HTTP(S) endpoint, not a
    # destination for this child to contact or a URL copied from a download.
    labels = host.split(".") if host else []
    source.require(url.scheme in {"http", "https"} and len(value) <= 250
                   and host not in {"localhost", "127.0.0.1", "0.0.0.0"}
                   and len(labels) >= 2 and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p)
                                                for p in labels)
                   and not host.startswith("127.") and not host.endswith(".localhost")
                   and url.username is None and url.password is None and url.path == "/pivot2/"
                   and not url.query and not url.fragment and (url.port is None or 0 < url.port < 65536)
                   and value.isascii() and not any(c.isspace() for c in value), "Expected an internal /pivot2/ URL")
    return value


def private_write(file, data):
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def child_command(argv, *, log, secret=None):
    subprocess.run(argv, input=secret, env=SAFE_ENV, stdout=log,
                   stderr=subprocess.STDOUT, check=True, timeout=60)


@contextlib.contextmanager
def child(argv, *, log, pass_fds=()):
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, env=SAFE_ENV,
                               stdout=log, stderr=subprocess.STDOUT, pass_fds=pass_fds)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@contextlib.contextmanager
def bound(excluded):
    with contextlib.ExitStack() as stack:
        for _ in range(10):
            listener = stack.enter_context(socket.socket())
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            if listener.getsockname()[1] not in excluded:
                yield listener
                return
        raise OSError("No free instance port")


def pg_owned(process, data, port):
    if process.poll() is not None:
        raise OSError("New database process exited")
    try:
        with (data / "postmaster.pid").open() as stream:
            fields = stream.read(4096).splitlines()
    except FileNotFoundError:
        return False
    return (len(fields) >= 8 and fields[0] == str(process.pid) and fields[1] == str(data)
            and fields[3] == str(port) and fields[5] == "127.0.0.1" and fields[7].strip() == "ready")


def wait_db(process, data, port):
    deadline = time.monotonic() + DEADLINE
    while time.monotonic() < deadline:
        if pg_owned(process, data, port):
            return
        time.sleep(0.04)
    raise OSError("New database never became ready")


def migrate(launcher_src, log, process, data, db_port, instance, password, admin_password, payload):
    db = "pivot_" + instance
    launcher_src.require(pg_owned(process, data, db_port), "New database ownership not verified")
    # libpq service/hostaddr settings from the installing shell may override
    # connection defaults. Make all database calls in the sanitized child.
    bootstrap = """
import json
import sys
from pathlib import Path
import psycopg
from psycopg import sql
data, port, db, pid = sys.argv[1:]
values = json.load(sys.stdin)

def owned():
    with (Path(data) / "postmaster.pid").open() as lock:
        fields = lock.read(4096).splitlines()
    return (len(fields) >= 8 and fields[0] == pid and fields[1] == data
            and fields[3] == port and fields[5] == "127.0.0.1" and fields[7].strip() == "ready")

if not owned():
    raise RuntimeError("New database ownership not verified")
with psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=port, user="pivot_bootstrap",
                     password=values["bootstrap"], dbname="postgres", autocommit=True,
                     connect_timeout=3) as conn:
    if not owned() or conn.execute("show data_directory").fetchone()[0] != data:
        raise RuntimeError("Unexpected database endpoint")
    conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(db), sql.Literal(values["role"])))
    conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(db), sql.Identifier(db)))
"""
    child_command([sys.executable, "-I", "-B", "-c", bootstrap, str(data), str(db_port), db, str(process.pid)],
                  log=log, secret=json.dumps({"bootstrap": admin_password, "role": password}).encode())
    code = """
import sys
from pathlib import Path
from alembic import command
from alembic.config import Config
root = Path(sys.argv[1])
payload = Path(sys.argv[2])
sys.path.insert(0, str(payload))
import pivot_ledger.schema as schema
if Path(schema.__file__).resolve() != payload / "pivot_ledger/schema.py":
    raise RuntimeError("Selected database schema not loaded")
config = Config(str(root / "alembic.ini"))
config.set_main_option("prepend_sys_path", str(payload))
config.set_main_option("script_location", str(root / "migrations"))
config.set_main_option("sqlalchemy.url", sys.stdin.read())
command.upgrade(config, "head")
"""
    dsn = f"postgresql+psycopg://{db}:{password}@127.0.0.1:{db_port}/{db}"
    launcher_src.require(pg_owned(process, data, db_port), "Database exited before migration")
    child_command([sys.executable, "-I", "-B", "-c", code, str(FOUNDATION), str(payload)], log=log, secret=dsn.encode())


def get(port, path, limit):
    with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=1)) as conn:
        conn.request("GET", path)
        with conn.getresponse() as resp:
            body = resp.read(limit + 1)
            if resp.status != 200 or len(body) > limit:
                raise OSError("Unexpected selected Web response")
            return body


def web_entry(html, hashes):
    class Scripts(HTMLParser):
        entries = []

        def handle_starttag(self, tag, attrs):
            if tag == "base" or (tag == "script" and len(dict(attrs)) != len(attrs)):
                raise ValueError("Ambiguous selected entry")
            if tag == "script":
                attrs = dict(attrs)
                src = attrs.get("src")
                if (attrs.get("type") != "module" or not isinstance(src, str)
                        or not re.fullmatch(r"/pivot2/assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,155}\.js", src)):
                    raise ValueError("Unexpected script in selected page")
                self.entries.append(src)

        def handle_data(self, data):
            if self.cdata_elem == "script" and data.strip():
                raise ValueError("Unexpected inline script")

    parser = Scripts()
    parser.feed(html.decode("utf-8"))
    parser.close()
    if len(parser.entries) != 1:
        raise ValueError("Expected the selected page's single module entry")
    src = parser.entries[0]
    name = "frontend/dist" + src.removeprefix("/pivot2")
    if name not in hashes:
        raise ValueError("Module entry is not in the signed file table")
    return src, name


def wait_web(child_process, port, manifest, payload):
    hashes = manifest["files"]
    index = "frontend/dist/index.html"
    entry, asset = web_entry((payload / index).read_bytes(), hashes)
    end = time.monotonic() + DEADLINE
    while time.monotonic() < end:
        if child_process.poll() is not None:
            raise OSError("Selected Web process exited")
        try:
            health = json.loads(get(port, "/pivot2/api/health", 1024))
            html = get(port, "/pivot2/", (payload / index).stat().st_size)
            js = get(port, entry, (payload / asset).stat().st_size)
            if (health.get("ok") is True and health.get("contract") == "pivot2"
                    and hashlib.sha256(html).hexdigest() == hashes[index]
                    and hashlib.sha256(js).hexdigest() == hashes[asset]
                    and child_process.poll() is None):
                return
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(0.05)
    raise OSError("The selected Web build did not pass local readiness checks")


def web_command(*args):
    launch, selected, profile, key, foundation_sha, fd = args[:6]
    command = [sys.executable, "-I", "-B", launch.__file__, "--selected", selected["directory"],
               "--public-key", key.hex(), "--feed-sha256", selected["feed_sha256"],
               "--base-sha256", foundation_sha, "--serve-profile", str(profile), "--listener-fd", str(fd)]
    if len(args) == 7 and args[6]:
        command += ["--resume-activated"]
    return command


def cluster_id(pg_bin, data, source):
    source.private_root(data)
    control = Path(pg_bin).resolve() / "pg_controldata"
    details = subprocess.run([str(control), "-D", str(data)], env=SAFE_ENV, check=True,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5).stdout
    match = re.search(rb"^Database system identifier:\s+([0-9]{10,20})\s*$", details, re.MULTILINE)
    source.require(match is not None, "Could not verify PostgreSQL cluster identity")
    return match[1].decode("ascii")


def pg_command(postgres, data, port):
    return [str(postgres), "-D", str(data), "-h", "127.0.0.1", "-p", str(port),
            "-c", "unix_socket_directories=", "-c", "log_min_error_statement=panic"]


def ready_proof(manifest, port, domain):
    return {"state": "local-ready", "version": manifest["version"], "build_id": manifest["build_id"],
            "local_port": port, "internal_url": domain, "ingress_verified": False}


@contextlib.contextmanager
def first_install(launch, source, *, home, pg_bin, key, foundation_sha, domain, magpie_port, magpie_web_port):
    source.require(os.geteuid() != 0 and sys.platform == "linux" and os.uname().machine == "x86_64",
                   "Use a non-root Linux x86_64 instance owner")
    domain = ingress(domain, source)
    source.require(type(key) is bytes and len(key) == 32 and any(key) and source.HEX.fullmatch(foundation_sha),
                   "Invalid independently provisioned trust pin")
    magpie = {magpie_port, magpie_web_port}
    source.require(len(magpie) == 2 and all(source.positive(p, 65535) and p >= 1024
                   and p not in launch.PORTS for p in magpie), "Use dedicated local Magpie ports")
    postgres, initdb, control = (Path(pg_bin).resolve() / name for name in ("postgres", "initdb", "pg_controldata"))
    source.require(all(p.is_file() and os.access(p, os.X_OK) for p in (postgres, initdb, control)),
                   "Install the trusted PostgreSQL binaries first")
    launch.check_foundation(source)
    home = Path(home).absolute()
    source.private_root(home.parent)
    source.require(not os.path.lexists(home), "Install into a new directory; do not overwrite an instance")
    home.mkdir(mode=0o700)
    receipts = launch.activation_module()
    with receipts.lease(home, source):
        stage_root = home / "versions"
        stage_root.mkdir(mode=0o700)
        staged = source.stage(stage_root, key)
        payload, manifest = launch.selected(source, staged["directory"], key, staged["feed_sha256"], foundation_sha)
        ident = secrets.token_hex(12)
        profile = home / ("instance-" + ident) / "web.json"
        profile.parent.mkdir(mode=0o700)
        pg = home / "postgres"
        password, admin_password = secrets.token_hex(24), secrets.token_hex(24)
        init_password = home / "bootstrap-password"
        private_write(init_password, (admin_password + "\n").encode())

        log_fd = os.open(home / "first-install.log", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(log_fd, "wb") as log:
            try:
                child_command([str(initdb), "-D", str(pg), "-U", "pivot_bootstrap", "--encoding=UTF8",
                               "--no-locale", "--auth-host=scram-sha-256", "--auth-local=scram-sha-256",
                               "--pwfile", str(init_password)], log=log)
            finally:
                init_password.unlink()
            excluded = launch.PORTS | magpie
            with bound(excluded) as reserve_db, bound(excluded | {reserve_db.getsockname()[1]}) as listener:
                db_port = reserve_db.getsockname()[1]
                port = listener.getsockname()[1]
                listener.listen(128)
                # PostgreSQL opens its own port. Prove the child and its new private
                # data directory own it before sending even disposable credentials.
                reserve_db.close()
                with child(pg_command(postgres, pg, db_port), log=log) as database:
                    wait_db(database, pg, db_port)
                    migrate(source, log, database, pg, db_port, ident, password, admin_password, payload)
                    record = {"profile": str(profile), "http_port": port, "db_port": db_port, "magpie_port": magpie_port,
                              "magpie_web_port": magpie_web_port, "db_password": password,
                              "admin_token": secrets.token_hex(24)}
                    private_write(profile, json.dumps(record).encode())
                    cmd = web_command(launch, staged, profile, key, foundation_sha, listener.fileno())
                    with child(cmd, log=log, pass_fds=(listener.fileno(),)) as web:
                        listener.close()
                        wait_web(web, port, manifest, payload)
                        activation = {
                            "v": 1, "home": str(home), "profile": str(profile.relative_to(home)),
                            "profile_sha256": hashlib.sha256(launch.read_private(profile, 4096, source)).hexdigest(),
                            "slot": str(payload.parent.relative_to(home)), "feed_sha256": staged["feed_sha256"],
                            "key_sha256": hashlib.sha256(key).hexdigest(), "base_sha256": foundation_sha,
                            "database_id": cluster_id(pg_bin, pg, source), "internal_url": domain,
                            **{field: manifest[field] for field in ("version", "build_id", "sequence")},
                        }
                        receipts.commit(home, activation)
                        yield ready_proof(manifest, port, domain), database, web


@contextlib.contextmanager
def pinned_port(port):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        yield listener


@contextlib.contextmanager
def resume(launch, source, *, home, pg_bin, key, foundation_sha, plan=None, feed=None, confirm=None):
    source.require(os.geteuid() != 0 and sys.platform == "linux" and os.uname().machine == "x86_64",
                   "Use a non-root Linux x86_64 instance owner")
    launch.check_foundation(source)
    home = Path(home).absolute()
    receipts = launch.activation_module()
    with receipts.lease(home, source):
        active, profile, slot = receipts.inspect(launch, source, home, key, foundation_sha)
        domain = ingress(active["internal_url"], source)
        payload, manifest = launch.selected(source, slot, key, active["feed_sha256"], foundation_sha,
                                            activated=active)
        _, settings = launch.provision(source, profile, payload, activated_profile=(profile, active["profile_sha256"]))
        port, db_port = settings["port"], urlsplit(settings["database_url"]).port
        pg = home / "postgres"
        source.require(cluster_id(pg_bin, pg, source) == active["database_id"],
                       "Activated database cluster differs")
        change = None
        if plan is not None or confirm is not None:
            switch = launch.switch_module()
            change = switch.Change(launch, source, home, active, (payload, manifest), key, foundation_sha,
                                   slot=plan, feed=feed, confirm=confirm)
            if confirm is None:
                yield change.preview(), None, None
                return
        postgres = Path(pg_bin).resolve() / "postgres"
        log_fd = os.open(home / "first-install.log", os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(log_fd, "ab") as log, pinned_port(db_port) as reserve_db, pinned_port(port) as listener:
            info = os.fstat(log.fileno())
            source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                           and info.st_nlink == 1 and not info.st_mode & 0o077,
                           "Untrusted instance log")
            listener.listen(128)
            reserve_db.close()
            with child(pg_command(postgres, pg, db_port), log=log) as database, contextlib.ExitStack() as stack:
                wait_db(database, pg, db_port)
                selection = {"directory": str(slot), "feed_sha256": active["feed_sha256"]}
                fds = (listener.fileno(),)
                if change:
                    switch.check_db(log, FOUNDATION, payload, settings["database_url"])
                    source.require(pg_owned(database, pg, db_port), "Database ownership changed before switch")
                    payload, manifest = change.payload, change.manifest
                    selection = {"directory": str(change.slot), "feed_sha256": change.target["feed_sha256"]}
                cmd = web_command(launch, selection, profile, key, foundation_sha, listener.fileno(), not change)
                if change:
                    channels = change.fence(stack)
                    cmd.extend(["--switch-fds", *map(str, channels)])
                    fds += channels
                with child(cmd, log=log, pass_fds=fds) as web:
                    listener.close()
                    wait_web(web, port, manifest, payload)
                    if change:
                        source.require(pg_owned(database, pg, db_port), "Database exited before activation")
                        change.promote(web, database)
                    yield ready_proof(manifest, port, domain), database, web


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", type=Path, required=True)
    parser.add_argument("--pg-bin", type=Path, required=True, help="Trusted PostgreSQL bin directory")
    parser.add_argument("--public-key", required=True)
    parser.add_argument("--base-sha256", required=True)
    parser.add_argument("--magpie-port", type=int)
    parser.add_argument("--magpie-web-port", type=int)
    parser.add_argument("--internal-url")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true", help="Restart the activated instance; never re-install")
    mode.add_argument("--plan-switch", metavar="SLOT", help="Check a staged frontend and request owner confirmation")
    mode.add_argument("--confirm-switch", metavar="CHALLENGE", help="Apply the exact unexpired local proposal")
    parser.add_argument("--feed-sha256", help="Digest of the staged feed, required only for --plan-switch")
    args = parser.parse_args(argv)
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.exit(2, "Start the trusted installer with python -I -B\n")
    os.umask(0o077)
    launch = load_foundation()
    source = launch.foundation()

    def stopping(_sig, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stopping)
    try:
        source.require(source.HEX.fullmatch(args.public_key), "Invalid release public key")
        shared = {"home": args.install_dir, "pg_bin": args.pg_bin, "key": bytes.fromhex(args.public_key),
                  "foundation_sha": args.base_sha256}
        options = (args.internal_url, args.magpie_port, args.magpie_web_port)
        source.require((args.plan_switch is not None) == (args.feed_sha256 is not None),
                       "Use --plan-switch and --feed-sha256 together")
        if args.resume or args.plan_switch is not None or args.confirm_switch is not None:
            source.require(all(v is None for v in options), "Use the original URL and ports")
            run = resume(launch, source, **shared, plan=args.plan_switch,
                         feed=args.feed_sha256, confirm=args.confirm_switch)
        else:
            source.require(all(v is not None for v in options), "Specify the initial URL and dedicated Magpie ports")
            run = first_install(launch, source, **shared, domain=args.internal_url, magpie_port=args.magpie_port,
                                magpie_web_port=args.magpie_web_port)
        with run as (ready, database, web):
            print(json.dumps(ready), flush=True)
            if args.plan_switch is not None:
                return
            while database.poll() is None and web.poll() is None:
                time.sleep(0.25)
            raise OSError("An owned child process exited")
    except KeyboardInterrupt:
        return
    except source.Mismatch as error:
        parser.exit(2, f"{error}\n")
    except Exception:
        parser.exit(2, "Could not start the instance; inspect its activation and private log before recovery.\n")


if __name__ == "__main__":
    main()
