"""First-install one isolated Pivot instance from an explicitly pinned Release.

Run this trusted script with the provisioned Python environment and -I -B.
``--tag vX.Y.Z`` and full 40-hex ``--commit`` must be read independently from
GitHub by the caller; ``--source-channel`` is ``stable`` by default and only a
test instance passes ``test``. The source comes only from the original
repository's immutable GitHub Release matching that exact tag/commit/channel,
never a branch, WIP, demo or a download-supplied key. The channel is bound to
the instance's service and activation record. The provisioned trusted ingress
key is handed to the source service on the first start; the activation record
binds only its digest, the derived origin and the channel. A resume re-reads
the same key file and refuses drift. This controller supervises its own
PostgreSQL and Web children in the foreground; it creates a new private
instance directory, database and profile and never opens a public port.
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
import tempfile
import time
import types
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

FOUNDATION = Path(__file__).resolve().parents[1]
if not __package__:
    # The README/STAGING command runs this file as a script with -I -B, so
    # there is no package context and -I keeps cwd/PYTHONPATH off sys.path.
    # Like tools/source_service.py, create one private package whose __path__
    # is only this script's trusted foundation; never fall back to sys.path.
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -B for the trusted first installer")
    __package__ = "_pivot_installer"
    package = sys.modules[__package__] = types.ModuleType(__package__)
    package.__path__ = [str(FOUNDATION / "tools")]

# Both invocation forms (tools.first_install and the -I -B script above) now
# resolve the channel binding from the same trusted foundation package.
from . import source_release_monitor as discovery

DEADLINE = 20
SAFE_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
PORTS = {83, 3425, 3430, 3645, 5432, 8441, 8442, 13426, 18771, 52188}
FIELDS = {"profile", "http_port", "db_port", "magpie_port", "magpie_web_port",
          "db_password", "admin_token"}
ACTIVE_FIELDS = {"v", "home", "profile", "profile_sha256", "slot", "tag", "commit",
                 "assets_sha256", "database_id", "internal_url", "pg_bin", "source_channel",
                 "update_origin", "update_key_file", "update_key_sha256", "github_read_credential"}
_KEY_NAME = "ingress-update.key"
# Fixed, private instance-owned credential path. Rotation: the deployment owner
# replaces the bytes of this 0600 file in place (same uid, shape and permissions);
# resume and every discovery poll re-read it. No token value or header is stored
# in active.json, profiles, logs, argv, build outputs or API responses.
_CREDENTIAL_NAME = "github-release-read.token"
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{32,128}\n?\Z")
_SHA = re.compile(r"[0-9a-f]{64}")
_ORIGIN = re.compile(r"https?://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[1-9][0-9]{0,4})?\Z")


def load_foundation():
    """Load the pinned source, Web builder and optional read credential from the trusted foundation."""
    base = sys.modules.get(__package__)
    if base is None or getattr(base, "__path__", None) != [str(FOUNDATION / "tools")]:
        # Imported or tested as tools.first_install (or loaded by runpy without
        # the direct-script bootstrap): install the same trusted package.
        base = types.ModuleType(__package__)
        base.__path__ = [str(FOUNDATION / "tools")]
        sys.modules[__package__] = base
    source = importlib.import_module(__package__ + ".stable_source")
    builder = importlib.import_module(__package__ + ".source_update_stage")
    credential = importlib.import_module(__package__ + ".github_read_credential")
    return source, builder, credential


def load_credential(source):
    """Load the credential module from the same trusted foundation as source."""
    return importlib.import_module(".github_read_credential", source.__package__)


def ingress(value, source):
    url = urlsplit(value)
    host = url.hostname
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


def update_origin(domain):
    """Derive the trusted browser origin exactly from the validated ingress URL."""
    url = urlsplit(domain)
    return f"{url.scheme}://{url.netloc}"


def private_key(path, source):
    """Verify one private ingress key file; return only its digest and bytes."""
    path = Path(path).absolute()
    source.private_root(path.parent)
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as stream:
        info = os.fstat(stream.fileno())
        source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                       and info.st_nlink == 1 and not info.st_mode & 0o077
                       and info.st_size <= 129, "Use a private 0600 update key file")
        raw = stream.read(130)
    try:
        shape = bool(_KEY_SHAPE.fullmatch(raw.decode("ascii")))
    except UnicodeDecodeError:
        shape = False
    source.require(shape, "Expected an independent 32-128 character ingress key")
    return hashlib.sha256(raw).hexdigest(), raw


def key_binding(active, *, domain, origin, key_file, key_sha):
    """Bind the active instance to one origin and one independent key file."""
    return (active["update_origin"] == origin == update_origin(domain)
            and active["update_key_file"] == key_file.name
            and active["update_key_sha256"] == key_sha
            and _ORIGIN.fullmatch(origin) and _SHA.fullmatch(key_sha)
            and key_file.name == _KEY_NAME)


def child_command(argv, *, log, secret=None):
    subprocess.run(argv, input=secret, env=SAFE_ENV, stdout=log,
                   stderr=subprocess.STDOUT, check=True, timeout=300)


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


@contextlib.contextmanager
def pinned_port(port):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        yield listener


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


def migrate(source, log, process, data, db_port, instance, password, admin_password, root):
    db = "pivot_" + instance
    source.require(pg_owned(process, data, db_port), "New database ownership not verified")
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
sys.path.insert(0, str(root))
import pivot_ledger.schema as schema
if Path(schema.__file__).resolve() != root / "pivot_ledger/schema.py":
    raise RuntimeError("Selected database schema not loaded")
config = Config(str(root / "alembic.ini"))
config.set_main_option("prepend_sys_path", str(root))
config.set_main_option("script_location", str(root / "migrations"))
config.set_main_option("sqlalchemy.url", sys.stdin.read())
command.upgrade(config, "head")
"""
    dsn = f"postgresql+psycopg://{db}:{password}@127.0.0.1:{db_port}/{db}"
    source.require(pg_owned(process, data, db_port), "Database exited before migration")
    child_command([sys.executable, "-I", "-B", "-c", code, str(root)], log=log, secret=dsn.encode())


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


def wait_web(child_process, port, entry, index, asset):
    end = time.monotonic() + DEADLINE
    while time.monotonic() < end:
        if child_process.poll() is not None:
            raise OSError("Selected Web process exited")
        try:
            health = json.loads(get(port, "/pivot2/api/health", 1024))
            if (health.get("ok") is True and health.get("contract") == "pivot2"
                    and get(port, "/pivot2/", len(index)) == index
                    and get(port, entry, len(asset)) == asset
                    and child_process.poll() is None):
                return
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(0.05)
    raise OSError("The selected Web build did not pass local readiness checks")


def web_command(root, profile, profile_sha, pg_bin, system_id, tag, commit, assets_sha, fd,
                channel, *, origin, key_file, credential_file=None, resume=False):
    command = [sys.executable, "-I", "-B", str(root / "tools/source_service.py"),
               "--tag", tag, "--commit", commit, "--assets-sha256", assets_sha,
               "--profile", str(profile), "--profile-sha256", profile_sha,
               "--pg-bin", str(pg_bin), "--pg-system-id", system_id,
               "--source-channel", channel, "--listener-fd", str(fd),
               "--update-origin", origin, "--update-key-file", str(key_file)]
    if credential_file is not None:
        # Only the private file path is passed, never the token bytes or header.
        command += ["--github-read-credential-file", str(credential_file)]
    if resume:
        command.append("--resume-activated")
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


def ready_proof(tag, commit, port, domain):
    return {"state": "local-ready", "tag": tag, "commit": commit, "version": tag[1:],
            "local_port": port, "internal_url": domain, "ingress_verified": False}


@contextlib.contextmanager
def first_install(source, builder, *, home, pg_bin, domain, magpie_port, magpie_web_port,
                  tag, commit, channel, key_file, credential_file=None, credential=None,
                  proxy=None, ca=None):
    source.require(os.geteuid() != 0 and sys.platform == "linux" and os.uname().machine == "x86_64",
                   "Use a non-root Linux x86_64 instance owner")
    source.require(not any(k.startswith("PG") for k in os.environ), "Use a clean database environment")
    domain = ingress(domain, source)
    origin = update_origin(domain)
    key_file = Path(key_file).absolute()
    key_sha, key_bytes = private_key(key_file, source)
    credential = credential or load_credential(source)
    if credential_file is not None:
        credential_file = Path(credential_file).absolute()
        # An explicitly configured but missing/invalid credential stops first
        # install here; no anonymous fallback and no token in any child argv.
        credential_bytes = credential.read_private(credential_file)
        credential.configure(credential_file)
    else:
        credential_bytes = None
    magpie = {magpie_port, magpie_web_port}
    source.require(len(magpie) == 2 and all(type(p) is int and 1024 <= p <= 65535 and p not in PORTS
                   for p in magpie), "Use dedicated local Magpie ports")
    postgres, initdb, control = (Path(pg_bin).resolve() / name for name in ("postgres", "initdb", "pg_controldata"))
    source.require(all(p.is_file() and os.access(p, os.X_OK) for p in (postgres, initdb, control)),
                   "Install the trusted PostgreSQL binaries first")
    source.configure_transport(proxy=proxy, ca=ca)
    # The Web builder reads the same credential-free egress from its own env;
    # forward explicitly rather than depending on the installing shell.
    if proxy:
        os.environ["HTTPS_PROXY"] = proxy
    if ca:
        os.environ["NODE_EXTRA_CA_CERTS"] = str(Path(ca).resolve())
        os.environ["SSL_CERT_FILE"] = str(Path(ca).resolve())
    tag, commit, channel = source.live_pin(tag, commit, channel)
    tag, commit, release = source.release_identity(tag, commit, channel)
    name, size, digest = source.archive_identity(release, tag, commit, channel)
    home = Path(home).absolute()
    source.private_root(home.parent)
    source.require(not os.path.lexists(home), "Install into a new directory; do not overwrite an instance")
    home.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=home, prefix=".source-") as work:
        checkout = Path(work) / "checkout"
        with source.download_archive(tag, name, size, digest, Path(work)) as archive:
            source.extract_source(archive, checkout)
            archive.seek(0)
            blobs = source.archive_blobs(archive)
        # Fetch the same pinned annotated tag; every blob must match the archive.
        source.checkout(checkout, tag, commit, channel)
        source.require(source.git_blobs(checkout, commit) == blobs,
                       "Source archive differs from the pinned commit")
        builder._build(checkout)
        assets_sha = builder._asset_pin(checkout)
        slot = home / ("source-" + commit[:12])
        source.require(not os.path.lexists(slot), "Selected slot already exists")
        checkout.rename(slot)
    root = slot
    content, entry = source.web_assets(root, assets_sha)

    ident = secrets.token_hex(12)
    profile = home / ("instance-" + ident) / "web.json"
    profile.parent.mkdir(mode=0o700)
    # The provisioned key file stays outside the served checkout; the instance
    # keeps its own private copy so a resume uses one unchanged file and path.
    instance_key = profile.parent / _KEY_NAME
    private_write(instance_key, key_bytes)
    instance_credential = None
    if credential_bytes is not None:
        instance_credential = profile.parent / _CREDENTIAL_NAME
        private_write(instance_credential, credential_bytes)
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
        excluded = PORTS | magpie
        with bound(excluded) as reserve_db, bound(excluded | {reserve_db.getsockname()[1]}) as listener:
            db_port = reserve_db.getsockname()[1]
            port = listener.getsockname()[1]
            listener.listen(128)
            reserve_db.close()
            with child(pg_command(postgres, pg, db_port), log=log) as database:
                wait_db(database, pg, db_port)
                system_id = cluster_id(pg_bin, pg, source)
                migrate(source, log, database, pg, db_port, ident, password, admin_password, root)
                record = {"profile": str(profile), "http_port": port, "db_port": db_port,
                          "magpie_port": magpie_port, "magpie_web_port": magpie_web_port,
                          "db_password": password, "admin_token": secrets.token_hex(24)}
                raw = json.dumps(record).encode()
                private_write(profile, raw)
                profile_sha = hashlib.sha256(raw).hexdigest()
                cmd = web_command(root, profile, profile_sha, pg_bin, system_id,
                                  tag, commit, assets_sha, listener.fileno(), channel,
                                  origin=origin, key_file=instance_key,
                                  credential_file=instance_credential)
                with child(cmd, log=log, pass_fds=(listener.fileno(),)) as web:
                    listener.close()
                    wait_web(web, port, entry, content["index.html"], content[entry.removeprefix("/pivot2/")])
                    activation = {"v": 1, "home": str(home), "profile": str(profile.relative_to(home)),
                                  "profile_sha256": profile_sha, "slot": root.relative_to(home).as_posix(),
                                  "tag": tag, "commit": commit, "assets_sha256": assets_sha,
                                  "database_id": system_id, "internal_url": domain,
                                  "pg_bin": str(Path(pg_bin).resolve()), "source_channel": channel,
                                  "update_origin": origin, "update_key_file": instance_key.name,
                                  "update_key_sha256": key_sha,
                                  "github_read_credential": instance_credential is not None}
                    private_write(home / "active.json", json.dumps(activation).encode())
                    yield ready_proof(tag, commit, port, domain), database, web


@contextlib.contextmanager
def resume(source, *, home, pg_bin, credential=None):
    source.require(os.geteuid() != 0 and sys.platform == "linux" and os.uname().machine == "x86_64",
                   "Use a non-root Linux x86_64 instance owner")
    source.require(not any(k.startswith("PG") for k in os.environ), "Use a clean database environment")
    credential = credential or load_credential(source)
    home = Path(home).absolute()
    source.private_root(home)
    path = home / "active.json"
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as stream:
        info = os.fstat(stream.fileno())
        source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                       and info.st_nlink == 1 and not info.st_mode & 0o077, "Untrusted activation record")
        active = source.canonical(stream.read(16384))
    tag, commit = active["tag"], active["commit"]
    _, _, channel = source.live_pin(tag, commit)
    source.require(active.keys() == ACTIVE_FIELDS and active["v"] == 1 and active["home"] == str(home)
                   and re.fullmatch(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", tag)
                   and re.fullmatch(r"[0-9a-f]{40}", commit)
                   and active["source_channel"] == channel
                   and re.fullmatch(r"[0-9a-f]{64}", active["assets_sha256"])
                   and re.fullmatch(r"[0-9a-f]{64}", active["profile_sha256"])
                   and re.fullmatch(r"[0-9]{10,20}", active["database_id"])
                   and re.fullmatch(r"source-[0-9a-f]{12}", active["slot"])
                   and re.fullmatch(r"instance-[0-9a-f]{24}/web.json", active["profile"])
                   and Path(active["pg_bin"]).resolve() == Path(pg_bin).resolve(),
                   "Activation belongs to a different installation, pin or channel")
    domain = ingress(active["internal_url"], source)
    origin = update_origin(domain)
    root = home / active["slot"]
    profile = home / active["profile"]
    source.require(active["update_key_file"] == _KEY_NAME
                   and type(active["github_read_credential"]) is bool,
                   "Invalid update key or read credential binding")
    key_file = profile.parent / active["update_key_file"]
    instance_credential = (profile.parent / _CREDENTIAL_NAME
                           if active["github_read_credential"] else None)
    if instance_credential is not None:
        # Re-read and rebind the same private instance-owned file on resume;
        # rotation is an in-place byte replacement, so the path never changes.
        credential.read_private(instance_credential)
        credential.configure(instance_credential)
    # The activation stores only the digest; the key itself is re-read from the
    # instance's private file on every resume. Content or origin drift stops here.
    key_sha, _ = private_key(key_file, source)
    source.require(key_binding(active, domain=domain, origin=origin,
                               key_file=key_file, key_sha=key_sha),
                   "Trusted update origin or ingress key drifted")
    source.private_root(root)
    raw = profile.read_bytes()
    source.require(hashlib.sha256(raw).hexdigest() == active["profile_sha256"]
                   and profile.stat().st_mode & 0o077 == 0, "Activated instance profile changed")
    conf = source.canonical(raw)
    source.require(conf.keys() == FIELDS and conf["profile"] == str(profile), "Invalid instance profile")
    port, db_port = conf["http_port"], conf["db_port"]
    source.require(all(type(p) is int and 1024 <= p <= 65535 for p in (port, db_port))
                   and port != db_port, "Invalid activated ports")
    source.require(cluster_id(pg_bin, home / "postgres", source) == active["database_id"],
                   "Activated database cluster differs")
    content, entry = source.web_assets(root, active["assets_sha256"])
    log_fd = os.open(home / "first-install.log", os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(log_fd, "ab") as log, pinned_port(db_port) as reserve_db, pinned_port(port) as listener:
        info = os.fstat(log.fileno())
        source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                       and info.st_nlink == 1 and not info.st_mode & 0o077, "Untrusted instance log")
        listener.listen(128)
        reserve_db.close()
        with child(pg_command(Path(pg_bin).resolve() / "postgres", home / "postgres", db_port), log=log) as database:
            wait_db(database, home / "postgres", db_port)
            cmd = web_command(root, profile, active["profile_sha256"], pg_bin, active["database_id"],
                              tag, commit, active["assets_sha256"], listener.fileno(),
                              active["source_channel"], origin=origin, key_file=key_file,
                              credential_file=instance_credential, resume=True)
            with child(cmd, log=log, pass_fds=(listener.fileno(),)) as web:
                listener.close()
                wait_web(web, port, entry, content["index.html"], content[entry.removeprefix("/pivot2/")])
                yield ready_proof(tag, commit, port, domain), database, web


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", type=Path, required=True)
    parser.add_argument("--pg-bin", type=Path, required=True, help="Trusted PostgreSQL bin directory")
    parser.add_argument("--tag", required=True, help="Exact independently read vX.Y.Z Release tag")
    parser.add_argument("--commit", required=True, help="Full 40-hex annotated-tag commit")
    parser.add_argument("--source-channel", choices=(discovery.STABLE, discovery.TEST),
                        default=discovery.STABLE,
                        help="stable: official stable Release (default); test: same-repo prerelease")
    parser.add_argument("--magpie-port", type=int)
    parser.add_argument("--magpie-web-port", type=int)
    parser.add_argument("--internal-url")
    parser.add_argument("--update-key-file", type=Path,
                        help="Private 0600 file with a 32-128 character ingress key, separate from the admin token")
    parser.add_argument("--github-read-credential-file", type=Path,
                        help="Optional private 0600 fine-grained token file for api.github.com reads only")
    parser.add_argument("--proxy", help="Credential-free HTTPS proxy for provisioned egress")
    parser.add_argument("--ca", type=Path, help="Provisioned CA bundle for provisioned egress")
    parser.add_argument("--resume", action="store_true", help="Restart the activated instance; never re-install")
    args = parser.parse_args(argv)
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.exit(2, "Start the trusted installer with python -I -B\n")
    os.umask(0o077)
    source, builder, credential = load_foundation()
    discovery.bind_source_channel(args.source_channel)
    source.live_pin(args.tag, args.commit, args.source_channel)
    if args.github_read_credential_file is not None and not args.resume:
        # Validate and bind the optional read credential before first install's
        # GitHub API reads. Resume always uses the instance-owned private file.
        credential.configure(args.github_read_credential_file)

    def stopping(_sig, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stopping)
    try:
        options = (args.internal_url, args.magpie_port, args.magpie_web_port)
        if args.resume:
            source.require(all(v is None for v in options) and args.update_key_file is None
                           and args.github_read_credential_file is None,
                           "Use the original URL, ports and instance key")
            run = resume(source, home=args.install_dir, pg_bin=args.pg_bin, credential=credential)
        else:
            source.require(all(v is not None for v in options) and args.update_key_file is not None,
                           "Specify the initial URL, dedicated Magpie ports and private update key file")
            run = first_install(source, builder, home=args.install_dir, pg_bin=args.pg_bin,
                                domain=args.internal_url, magpie_port=args.magpie_port,
                                magpie_web_port=args.magpie_web_port, tag=args.tag, commit=args.commit,
                                channel=args.source_channel, key_file=args.update_key_file,
                                credential_file=args.github_read_credential_file,
                                credential=credential, proxy=args.proxy, ca=args.ca)
        with run as (ready, database, web):
            print(json.dumps(ready), flush=True)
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
