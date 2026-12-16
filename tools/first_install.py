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
import subprocess
import sys
import time
import types
from pathlib import Path
from urllib.parse import quote, urlsplit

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


def wait_web(child_process, port, manifest, payload):
    hashes = manifest["files"]
    index = "frontend/dist/index.html"
    asset = next(n for n in sorted(hashes) if n.startswith("frontend/dist/assets/") and n.endswith(".js"))
    end = time.monotonic() + DEADLINE
    while time.monotonic() < end:
        if child_process.poll() is not None:
            raise OSError("Selected Web process exited")
        try:
            health = json.loads(get(port, "/pivot2/api/health", 1024))
            html = get(port, "/pivot2/", (payload / index).stat().st_size)
            js = get(port, "/pivot2/" + quote(asset.removeprefix("frontend/dist/")),
                     (payload / asset).stat().st_size)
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
    launch, selected, profile, key, foundation_sha, fd = args
    return [sys.executable, "-I", "-B", launch.__file__, "--selected", selected["directory"],
            "--public-key", key.hex(), "--feed-sha256", selected["feed_sha256"],
            "--base-sha256", foundation_sha, "--serve-profile", str(profile), "--listener-fd", str(fd)]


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
    postgres, initdb = (Path(pg_bin).resolve() / name for name in ("postgres", "initdb"))
    source.require(all(p.is_file() and os.access(p, os.X_OK) for p in (postgres, initdb)),
                   "Install the trusted PostgreSQL binaries first")
    launch.check_foundation(source)
    home = Path(home).absolute()
    source.private_root(home.parent)
    source.require(not os.path.lexists(home), "Install into a new directory; do not overwrite an instance")
    home.mkdir(mode=0o700)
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
        with bound(launch.PORTS | magpie) as reserve_db, bound(launch.PORTS | magpie) as listener:
            db_port = reserve_db.getsockname()[1]
            port = listener.getsockname()[1]
            listener.listen(128)
            # PostgreSQL opens its own port. Prove the child and its new private
            # data directory own it before sending even disposable credentials.
            reserve_db.close()
            with child([str(postgres), "-D", str(pg), "-h", "127.0.0.1", "-p", str(db_port),
                        "-c", "unix_socket_directories=", "-c", "log_min_error_statement=panic"], log=log) as database:
                wait_db(database, pg, db_port)
                migrate(source, log, database, pg, db_port, ident, password, admin_password, payload)
                record = {"http_port": port, "db_port": db_port, "magpie_port": magpie_port,
                          "magpie_web_port": magpie_web_port, "db_password": password,
                          "admin_token": secrets.token_hex(24)}
                private_write(profile, json.dumps(record).encode())
                cmd = web_command(launch, staged, profile, key, foundation_sha, listener.fileno())
                with child(cmd, log=log, pass_fds=(listener.fileno(),)) as web:
                    listener.close()
                    wait_web(web, port, manifest, payload)
                    yield {"state": "local-ready", "version": manifest["version"], "build_id": manifest["build_id"],
                           "local_port": port, "internal_url": domain, "ingress_verified": False}, database, web


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", type=Path, required=True)
    parser.add_argument("--pg-bin", type=Path, required=True, help="Trusted PostgreSQL bin directory")
    parser.add_argument("--public-key", required=True)
    parser.add_argument("--base-sha256", required=True)
    parser.add_argument("--magpie-port", type=int, required=True)
    parser.add_argument("--magpie-web-port", type=int, required=True)
    parser.add_argument("--internal-url", required=True)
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
        with first_install(launch, source, home=args.install_dir, pg_bin=args.pg_bin, key=bytes.fromhex(args.public_key),
                           foundation_sha=args.base_sha256, domain=args.internal_url, magpie_port=args.magpie_port,
                           magpie_web_port=args.magpie_web_port) as (ready, database, web):
            print(json.dumps(ready), flush=True)
            while database.poll() is None and web.poll() is None:
                time.sleep(0.25)
            raise OSError("An owned child process exited")
    except KeyboardInterrupt:
        return
    except source.Mismatch as error:
        parser.exit(2, f"{error}\n")
    except Exception:
        parser.exit(2, "Could not prepare or start the new instance; inspect the private log if present.\n")


if __name__ == "__main__":
    main()
