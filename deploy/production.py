"""Resident updater for the existing process-group installation without systemd.

The approved SSH account installs this controller separately from application
slots. Its Unix socket and update source are private to that account.
"""

from datetime import datetime, timezone, timedelta
import asyncio
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler


ROOT = Path.cwd().parents[3] if __name__ == "__main__" and sys.argv[1:] == ["app"] else Path.cwd()
STATE = ROOT / ".artifacts"
RUN = STATE / "production"
CURRENT = RUN / "current"
SLOTS = RUN / "releases"
PRIVATE = RUN / "controller"
SOCKET = PRIVATE / "rpc"
GATE = PRIVATE / "admission.json"
JOURNAL = PRIVATE / "operation.json"
PYTHON = ROOT / ".venv/bin/python"
CONFIG = STATE / "m1/worker-8441/pivot2.toml"
PG = STATE / "pgdata_dev"
API = "http://127.0.0.1:8441/"
MAX_BYTES = 512 * 1024 * 1024
STAGE = "preflight"
TARGET_SCHEMA = "0005"
COMPATIBLE_SCHEMAS = ("0003", "0004", "0005")
ALLOWED_NEW_MIGRATIONS = {
    "0004_perf_indexes.py": "26d642d241383409baa23c02fa99e839bfb1a9171eaba114c8e2bbf2466c464a",
    "0005_claim_index.py": "5d9284d627b7cfe15e8c62587783e9c570ea2a4f6218987af8a7b82ddbc31d8e",
}


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def protected(path, *, private=False):
    info = path.lstat()
    require(path.resolve(strict=True) == path and info.st_uid == os.geteuid()
            and not info.st_mode & (0o077 if private else 0o022), "unsafe_permissions")
    return path


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(json.dumps(data, sort_keys=True).encode())
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)
    sync(path.parent)


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def environment():
    config = Path.home() / ".config/pivot2"
    values = {}
    for line in protected(config / "local-stack.env", private=True).read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, raw = line.partition("=")
        require(sep and re.fullmatch(r"PIVOT_(?:MAGPIE|MODEL_CONSOLE)_[A-Z_]+", key), "invalid_profile")
        parsed = shlex.split(raw)
        require(len(parsed) <= 1, "invalid_profile")
        values[key] = parsed[0] if parsed else ""
    token = protected(config / "admin-token", private=True).read_text().strip()
    require(len(token) >= 32 and values.get("PIVOT_MAGPIE_URL") and values.get("PIVOT_MAGPIE_TOKEN"),
            "missing_profile")
    require((PG / "postmaster.pid").is_file() and CONFIG.is_file(), "missing_runtime")
    return {**values, "HOME": str(Path.home()), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": "/run/pivot2-runtime", "PIVOT_ADMIN_TOKEN": token,
            "PIVOT_DATABASE_URL": f"postgresql+psycopg://postgres:@/pivot2_dev?host={PG}",
            "PIVOT_ARTIFACTS_DIR": str(protected(STATE / "blobs")),
            "PIVOT_ATTACHMENTS_DIR": str(protected(STATE / "private-attachments")),
            "PIVOT_HOST": "127.0.0.1", "PIVOT_PORT": "8441", "PYTHONDONTWRITEBYTECODE": "1"}


def identity(slot):
    require(slot.parent == SLOTS and slot.resolve(strict=True) == slot, "invalid_slot")
    data = read(slot / "production-release.json")
    require(data["channel"] == "production" and re.fullmatch(r"2\.0\.\d{12,20}", data["version"])
            and data["commit_sha"] == data["build_id"] == slot.name and re.fullmatch("[a-f0-9]{40}", slot.name)
            and re.fullmatch("[a-f0-9]{64}", data["artifact_sha256"]), "invalid_identity")
    return data


def unpack(archive, meta):
    require(digest(archive) == meta["artifact_sha256"], "archive_checksum")
    build = meta["build_id"]
    require(re.fullmatch("[a-f0-9]{40}", build) and build == meta["commit_sha"], "bad_build")
    final = SLOTS / build
    require(not final.exists() and not final.is_symlink(), "immutable_slot_exists")
    with tempfile.TemporaryDirectory(dir=SLOTS) as temp:
        slot = Path(temp) / build
        seen = set()
        total = 0
        with tarfile.open(archive, "r:") as tar:
            for member in tar:
                name = member.name
                total += member.size
                require(member.isreg() and not member.issparse() and member.size >= 0 and total <= MAX_BYTES
                        and len(seen) < 5000 and name not in seen and name == Path(name).as_posix()
                        and not Path(name).is_absolute() and ".." not in Path(name).parts
                        and not name.startswith(".") and name != "production-release.json",
                        "invalid_archive_member")
                seen.add(name)
                path = slot / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(tar.extractfile(member).read())
                if member.mode & 0o111:
                    path.chmod(0o700)
        require({"pivot_app/main.py", "pivot_worker/__main__.py", "frontend/dist/index.html",
                 "deploy/production.py", "pivot_release_update/fence.py"} <= seen, "incomplete_archive")
        require(digest(slot / "deploy/production.py") == digest(Path(__file__)), "wrong_controller")
        if "inputs" in meta:
            # Old slots predate the input manifest and retain their existing compatibility path.
            inputs = meta["inputs"]
            require("pyproject.toml" in seen and digest(slot / "pyproject.toml") == inputs["pyproject_sha256"]
                    and migrations(slot) == inputs["migrations"], "release_inputs_mismatch")
        require(migrations_allowed(migrations(CURRENT), migrations(slot)), "migration_required")
        save(slot / "production-release.json", meta)
        dist = slot / "frontend/dist"
        for entry in (slot, slot / "frontend", dist, *dist.rglob("*")):
            entry.chmod(0o755 if entry.is_dir() else 0o644)
        os.rename(slot, final)
        sync(SLOTS)
    require(identity(final) == meta, "wrong_metadata")
    return final


def migrations(slot):
    return {p.name: digest(p) for p in (slot / "migrations/versions").glob("*.py")}


def migrations_allowed(current, candidate):
    if not current.items() <= candidate.items():
        return False
    added = {name: sha for name, sha in candidate.items() if name not in current}
    return added.items() <= ALLOWED_NEW_MIGRATIONS.items()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("unexpected_redirect")


def get(base, path, expected=200):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        response = opener.open(base + path, timeout=6)
    except HTTPError as error:
        response = error
    with response:
        require(response.status == expected, "unexpected_http_status")
        data = response.read(16 * 1024 * 1024 + 1)
        require(len(data) <= 16 * 1024 * 1024, "oversized_response")
        return data


def health(base, meta):
    reply = json.loads(get(base, "api/health"))
    require(reply.get("ok") is True and reply["contract"] == "pivot2" and all(
        reply[key] == meta[key] for key in ("version", "build_id", "commit_sha", "artifact_sha256")),
        "health_mismatch")


def heartbeat(since):
    cfg = tomllib.loads(CONFIG.read_text())
    worker = read(Path(cfg["state_dir"]) / "enrollment.json")["worker_id"]
    rows = json.loads(get(API, "api/v1/user/workers"))
    for row in rows:
        if row["id"] == worker and not row["revoked"] and not row["paused"] and row["last_seen_at"]:
            seen = datetime.fromisoformat(row["last_seen_at"]).timestamp()
            if since <= seen <= time.time() + 5 and time.time() - seen <= 120:
                return seen
    raise RuntimeError("no_fresh_heartbeat")


def checks(url, slot, since):
    meta = identity(slot)
    require(CURRENT.resolve(strict=True) == slot, "wrong_link")
    for role in ("8441", "worker"):
        require(process(role, slot), "service_missing")
    health(API, meta)
    health(url, meta)
    dist = slot / "frontend/dist"
    html = get(url, "").decode()
    require(html.encode() == (dist / "index.html").read_bytes(), "wrong_html")
    assets = set(re.findall(r'(?:src|href)=["\']/pivot2/(assets/[\w.-]+\.(?:js|css))["\']', html))
    require(all(any(a.endswith(ext) for a in assets) for ext in (".js", ".css")), "missing_entry")
    for asset in sorted(assets):
        require(hashlib.sha256(get(url, asset)).hexdigest() == digest(dist / asset), "wrong_asset")
    snapshot = json.loads(get(url, "api/v1/user/snapshot"))
    require(snapshot["session_id"] and isinstance(snapshot["tasks"], list), "invalid_snapshot")
    with database() as db:
        known_gaps = set()
        gaps_file = RUN / "known-artifact-gaps.json"
        if gaps_file.is_file() and not gaps_file.is_symlink():
            protected(gaps_file)
            raw_gaps = json.loads(gaps_file.read_text(encoding="utf-8"))
            if isinstance(raw_gaps, list):
                known_gaps = {item for item in raw_gaps if isinstance(item, str) and re.fullmatch(r"[0-9a-f]{64}", item)}
        artifact_warnings = []
        artifact_count = verify_artifact_store(db, known_missing=known_gaps, missing_found=artifact_warnings)
    routes = {"navigation": 403, "schedules": 403, "release-status": 403, "capabilities": 200, "daily": 200}
    for name, expected in routes.items():
        get(url, "api/v1/user/" + name, expected)
    seen = retry(lambda: heartbeat(since), 45)
    result = {"current": meta, "assets": len(assets), "tasks": len(snapshot["tasks"]),
            "artifacts": artifact_count,
            "worker_seen_at": datetime.fromtimestamp(seen, timezone.utc).isoformat(), "routes": routes}
    if artifact_warnings:
        result["artifact_warnings"] = artifact_warnings
    return result


def retry(action, seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return action()
        except (OSError, ValueError, RuntimeError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(.3)


def pidfile(role):
    return STATE / "local-stack" / (role + ".pid")


def process(role, slot):
    pid = pidfile(role)
    if not pid.exists():
        return None
    number = int(protected(pid).read_text())
    require(number > 1, "unsafe_pid")
    proc = Path("/proc") / str(number)
    if not proc.exists():
        return None
    args = (proc / "cmdline").read_bytes().split(b"\0")
    if not args[0] and (proc / "stat").read_text().split()[2] == "Z":
        return None
    app = b"pivot_app.main" in args or (b"app" in args and any(
        arg.startswith(os.fsencode(PRIVATE) + b"/controller-") for arg in args))
    worker = b"pivot_worker" in args and os.fsencode(CONFIG) in args
    require(proc.stat().st_uid == os.geteuid() and os.getpgid(number) == number
            and (proc / "cwd").resolve() == slot and (proc / "exe").resolve() == PYTHON.resolve()
            and (app if role == "8441" else worker), "unrecognized_process")
    return number


def stop(role, slot):
    pid = process(role, slot)
    if not pid:
        return
    os.killpg(pid, signal.SIGTERM)
    deadline = time.monotonic() + 15
    while process(role, slot):
        if time.monotonic() >= deadline:
            os.killpg(pid, signal.SIGKILL)
            kill_deadline = time.monotonic() + 10
            while process(role, slot):
                require(time.monotonic() < kill_deadline, "shutdown_timeout")
                time.sleep(.1)
            break
        time.sleep(.15)
    pidfile(role).unlink(missing_ok=True)


def start(role, slot):
    cmd = (["-I", "-B", __file__, "app"] if role == "8441"
           else ["-B", "-m", "pivot_worker", "run", "--config", str(CONFIG)])
    env = environment()
    if role == "worker":
        env["PYTHONPATH"] = str(slot)
    with (PRIVATE / "production.log").open("ab") as out:
        child = subprocess.Popen([PYTHON, *cmd], cwd=slot, env=env, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    save(pidfile(role), child.pid)


def database(*, readonly=True):
    import psycopg
    options = "-c statement_timeout=3000" + (" -c default_transaction_read_only=on" if readonly else "")
    db = psycopg.connect(host=str(PG), user="postgres", dbname="pivot2_dev", connect_timeout=3,
                         options=options)
    rows = db.execute("SELECT version_num FROM alembic_version").fetchall()
    if (db.execute("SHOW data_directory").fetchone()[0] != str(PG)
            or len(rows) != 1 or rows[0][0] not in COMPATIBLE_SCHEMAS):
        db.close()
        raise RuntimeError("database_mismatch")
    return db


def schema_version(db):
    rows = db.execute("SELECT version_num FROM alembic_version").fetchall()
    require(len(rows) == 1 and rows[0][0] in COMPATIBLE_SCHEMAS, "database_mismatch")
    return rows[0][0]


def busy(db):
    return db.execute("""SELECT EXISTS(SELECT 1 FROM jobs WHERE state='leased')
        OR EXISTS(SELECT 1 FROM messages WHERE status='processing')
        OR EXISTS(SELECT 1 FROM feedback_inbox WHERE lease IS NOT NULL)""").fetchone()[0]


def history(db):
    """Hash stable business columns inside PostgreSQL, so no business text leaves the database."""
    rows = {}
    for table, columns in (("tasks", "id,session_id,goal,artifacts"),
                           ("messages", "id,session_id,text"),
                           ("jobs", "id,task_id,artifact_refs"),
                           ("events", "id,task_id,kind")):
        rows[table] = dict(db.execute(
            f"SELECT id,encode(sha256(convert_to(row({columns})::text,'UTF8')), 'hex') FROM {table}"))
    return rows


def inventory(db):
    """Private recovery witness. No IDs, filenames or file contents in the receipt."""
    rows = history(db)
    files = {str(path.relative_to(STATE)): digest(path)
             for base in ("blobs", "private-attachments") for path in (STATE / base).rglob("*")
             if path.is_file() and not path.is_symlink()}
    return {"history": rows, "files": files}


def verify_artifact_store(db, *, known_missing=None, missing_found=None):
    """Verify historical references against the pinned production blob root."""
    allowed_missing = set(known_missing or ())
    digests = set()
    for table, column in (("tasks", "artifacts"), ("jobs", "artifact_refs")):
        for (values,) in db.execute(f"SELECT {column} FROM {table}"):
            for value in values or ():
                digest_value = value.get("sha256") if isinstance(value, dict) else None
                if isinstance(digest_value, str) and re.fullmatch(r"[0-9a-f]{64}", digest_value):
                    digests.add(digest_value)
    root = protected(STATE / "blobs")
    for digest_value in sorted(digests):
        path = root / digest_value
        if digest_value in allowed_missing and not path.exists() and not path.is_symlink():
            if missing_found is not None:
                missing_found.append(digest_value)
            continue
        require(path.resolve() == path and path.is_file() and digest(path) == digest_value,
                "artifact_gap")
    return len(digests)


def verify_data(witness):
    with database() as db:
        after = history(db)
        for table, rows in witness["history"].items():
            require(rows.items() <= after[table].items(), "history_changed")
    for name, sha in witness["files"].items():
        path = STATE / name
        require(path.resolve() == path and digest(path) == sha, "stored_file_changed")
    return {"history_preserved": {table: len(rows) for table, rows in witness["history"].items()},
            "files_preserved": len(witness["files"])}


def admit(slot, phase, *, fresh=False, schema=None):
    meta = identity(slot)
    if fresh:
        if schema is None:
            with database() as db:
                schema = schema_version(db)
        gate = {"build_id": slot.name, "version": meta["version"], "boot_id": secrets.token_hex(16),
                "install_id": "production", "schema": schema}
    else:
        gate = read(GATE)
        require(gate["build_id"] == slot.name, "wrong_gate")
    save(GATE, {**gate, "phase": phase})


def migrate(slot):
    """Apply the pinned forward-compatible migration while writers are quiesced."""
    with database() as db:
        current = schema_version(db)
    if current == TARGET_SCHEMA:
        return current
    require(current in ("0003", "0004"), "unsupported_schema_upgrade")
    needed = (
        ALLOWED_NEW_MIGRATIONS.items()
        if current == "0003"
        else ((name, sha) for name, sha in ALLOWED_NEW_MIGRATIONS.items() if name.startswith("0005_"))
    )
    for expected_name, expected_sha in needed:
        migration_file = slot / "migrations/versions" / expected_name
        require(migration_file.is_file() and digest(migration_file) == expected_sha, "migration_required")
    url = f"postgresql+psycopg://postgres:@/pivot2_dev?host={quote(str(PG), safe='/')}"
    script = (
        "import sys, psycopg\n"
        "from alembic import command\n"
        "from alembic.config import Config\n"
        "pg, ini, loc, url, target = sys.argv[1:6]\n"
        "with psycopg.connect(host=pg, user='postgres', dbname='pivot2_dev', connect_timeout=3) as db:\n"
        "    if db.execute('SHOW data_directory').fetchone()[0] != pg:\n"
        "        raise SystemExit('database_mismatch')\n"
        "cfg = Config(ini)\n"
        "cfg.set_main_option('script_location', loc)\n"
        "cfg.set_main_option('sqlalchemy.url', url.replace('%', '%%'))\n"
        "command.upgrade(cfg, target)\n"
    )
    env = {
        "HOME": str(Path.home()),
        "PATH": os.environ["PATH"],
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(slot),
        "PGOPTIONS": "-c lock_timeout=5000 -c statement_timeout=60000",
    }
    result = subprocess.run(
        [str(PYTHON), "-B", "-c", script, str(PG), str(slot / "alembic.ini"),
         str(slot / "migrations"), url, TARGET_SCHEMA],
        cwd=slot, env=env, capture_output=True, text=True, timeout=120,
    )
    require(result.returncode == 0,
            f"migration_failed: {(result.stderr or result.stdout).strip()[-300:]}")
    with database() as db:
        after = schema_version(db)
    require(after == TARGET_SCHEMA, "migration_incomplete")
    return after


def quiesce(slot, operation):
    """Drain existing leases. A table lock covers the legacy writer with no admission file."""
    with database() as db:
        require(not busy(db), "work_in_progress")
    fenced = GATE.exists() and read(GATE)["build_id"] == slot.name
    if fenced:
        admit(slot, "draining")
    try:
        with database(readonly=False) as db:
            db.execute("LOCK TABLE jobs, messages, feedback_inbox IN SHARE MODE NOWAIT")
            require(not busy(db), "work_in_progress")
            if fenced:
                admit(slot, "frozen")
            if "witness" not in operation:
                operation["witness"] = inventory(db)
            operation["phase"] = "stopping"
            save(JOURNAL, operation)
            stop("worker", slot)
            stop("8441", slot)
    except Exception:
        if fenced and process("8441", slot):
            admit(slot, "active")
        raise


def switch(slot):
    link = RUN / (".link-" + secrets.token_hex(10))
    link.symlink_to(slot)
    os.replace(link, CURRENT)
    sync(RUN)


def launch(url, slot, operation):
    switch(slot)
    if not process("8441", slot):
        admit(slot, "draining", fresh=True)
        start("8441", slot)
    meta = identity(slot)
    retry(lambda: health(API, meta), 35)
    since = time.time()
    if not process("worker", slot):
        start("worker", slot)
    evidence = checks(url, slot, since)
    return {**evidence, **verify_data(operation["witness"])}


def activate(slot):
    if GATE.exists() and read(GATE)["build_id"] == slot.name:
        admit(slot, "active")
        def ready():
            with build_opener(ProxyHandler({}), NoRedirect()).open(API + "api/health", timeout=3) as response:
                require(response.headers.get("X-Pivot-Ready") == "1", "runtime_not_ready")
        retry(ready, 20)


def restore(url, operation):
    global STAGE
    STAGE = "recovery"
    previous = SLOTS / operation["previous"]["build_id"]
    live = CURRENT.resolve(strict=True)
    require(identity(previous) == operation["previous"], "previous_slot_changed")
    if live != previous:
        require(identity(live) == operation["release"], "unknown_live_slot")
        quiesce(live, operation)
    result = launch(url, previous, operation)
    activate(previous)
    result["state"] = "rolled_back"
    save(RUN / "status.json", result)
    JOURNAL.unlink()
    sync(PRIVATE)
    return result


def install(url, meta, drill):
    global STAGE
    STAGE = "identity"
    previous = CURRENT.resolve(strict=True)
    require(identity(previous) == meta["previous"], "production_changed")
    release = meta["release"]
    require(re.fullmatch(r"2\.0\.\d{20}", release["version"]) and
            release["version"] > meta["previous"]["version"], "release_not_newer")
    STAGE = "verify_source"
    started = time.monotonic()
    candidate = unpack(PRIVATE / (release["artifact_sha256"] + ".tar"), release)
    result = {}
    for rehearse in ([True, False] if drill else [False]):
        STAGE = "quiesce"
        operation = dict(meta)
        try:
            quiesce(previous, operation)
            STAGE = "migrate"
            migrate(candidate)
            STAGE = "candidate"
            proof = launch(url, candidate, operation)
            if rehearse:
                STAGE = "drill"
                raise RuntimeError("controlled_rejection")
            STAGE = "activate"
            activate(candidate)
            result.update(proof, previous=meta["previous"], state="installed", install_seconds=time.monotonic() - started)
            save(RUN / "status.json", result)
            JOURNAL.unlink()
            sync(PRIVATE)
            return result
        except Exception as error:
            failed = STAGE
            if not JOURNAL.exists():
                raise
            rollback = restore(url, operation)
            if not (rehearse and failed == "drill" and str(error) == "controlled_rejection"):
                STAGE = failed + "_rolled_back"
                raise
            result["drill"] = {"rejected": proof, "recovered": rollback,
                               "seconds": time.monotonic() - started}


def serve_app():
    sys.path.insert(0, str(Path.cwd()))
    from fastapi.responses import JSONResponse
    import uvicorn
    from pivot_app.main import create_app
    from pivot_release_update.discovery import ReleasePreview
    from pivot_release_update.fence import WriteFence, read_admission
    from pivot_release_update.manifest import Release

    gate = read_admission(GATE, os.geteuid())
    require(gate.build_id == Path.cwd().name, "wrong_app_slot")
    fence = WriteFence(GATE, os.geteuid(), gate)

    def updater_ready():
        try:
            result = rpc({"action": "status"}, timeout=.3)
            return result["ok"] and result["verified"] and result["current"] == identity(Path.cwd())
        except (OSError, RuntimeError, ValueError, KeyError):
            return False

    def status(_plugins):
        current = Release(gate.version, gate.build_id, 0, gate.schema, 1)
        if updater_ready():
            now = datetime.now(timezone.utc)
            return ReleasePreview(current, "current", checked_at=now, valid_until=now + timedelta(minutes=1))
        return ReleasePreview(current, "unchecked")

    app = create_app(release_fence=fence, release_read=status)
    app.state.release_sibling_ready = True

    @app.middleware("http")
    async def admission(request, call_next):
        if (request.method not in ("GET", "HEAD") and not request.url.path.startswith("/api/v1/worker/")
                and (not fence.claims_enabled or not app.state.release_runtime_ready)):
            return JSONResponse({"detail": "更新中，请重试"}, status_code=503, headers={"Retry-After": "5"})
        response = await call_next(request)
        if request.url.path == "/api/health":
            response.headers["X-Pivot-Ready"] = "1" if app.state.release_runtime_ready else "0"
            if app.state.release_runtime_ready and fence.claims_enabled and await asyncio.to_thread(updater_ready):
                response.headers["X-Pivot-Updater"] = "ready"
        return response

    uvicorn.run(app, host="127.0.0.1", port=app.state.settings.port, timeout_graceful_shutdown=10)


def verify_data_for_check():
    with database() as db:
        witness = inventory(db)
    return verify_data(witness)


def preflight(url):
    if not CURRENT.exists():
        # No live slot does not imply an empty installation. Never initialize over data.
        if CURRENT.is_symlink() or any(path.exists() for path in (
                PG, CONFIG, JOURNAL, STATE / "blobs", STATE / "private-attachments",
                STATE / "dev/pg", STATE / "dev/blobs", STATE / "dev/attachments")) or (
                SLOTS.is_dir() and any(SLOTS.iterdir())):
            raise RuntimeError("existing_data_without_live_slot")
        raise RuntimeError("initial_install_required")
    require(sys.platform == "linux", "unsupported_process_supervisor")
    for path in (ROOT, STATE, RUN, SLOTS, STATE / "local-stack", CONFIG):
        protected(path)
    environment()
    with database() as db:
        require(not busy(db), "work_in_progress")
        schema = schema_version(db)
    slot = CURRENT.resolve(strict=True)
    return {**checks(url, slot, time.time() - 120), "schema": schema, "platform": sys.platform,
            "architecture": os.uname().machine, "python": sys.version.split()[0]}


def rpc(request, *, timeout=480):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(str(SOCKET))
        conn.sendall(json.dumps(request).encode() + b"\n")
        return json.loads(conn.makefile("rb").readline(65536))


def daemon():
    global STAGE
    with (PRIVATE / "lease").open("a") as lock, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as endpoint:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        url = read(PRIVATE / "origin.json")
        if JOURNAL.exists():
            restore(url, read(JOURNAL))
        SOCKET.unlink(missing_ok=True)
        endpoint.bind(str(SOCKET))
        endpoint.listen(4)
        while True:
            conn, _ = endpoint.accept()
            with conn:
                conn.settimeout(5)
                STAGE = "request"
                try:
                    request = json.loads(conn.makefile("rb").readline(4096))
                    action = request["action"]
                    if action == "status":
                        current = identity(CURRENT.resolve(strict=True))
                        receipt = read(RUN / "status.json")
                        result = {"current": current,
                                  "verified": not JOURNAL.exists() and receipt.get("current") == current}
                    elif action == "retire":
                        require(not JOURNAL.exists(), "recovery_pending")
                        endpoint.close()
                        conn.sendall(b'{"ok": true}\n')
                        return
                    elif action == "recover":
                        result = restore(url, read(JOURNAL)) if JOURNAL.exists() else preflight(url)
                    elif action == "rollback":
                        require(not JOURNAL.exists(), "recovery_pending")
                        target_id = (request.get("meta") or {}).get("build_id") or (read(RUN / "status.json").get("previous") or {}).get("build_id")
                        require(target_id and re.fullmatch(r"[0-9a-f]{40}", target_id), "no_previous_slot")
                        prev_slot = SLOTS / target_id
                        require(prev_slot.is_dir(), "missing_previous_slot")
                        live_slot = CURRENT.resolve(strict=True)
                        result = restore(url, {"previous": identity(prev_slot), "release": identity(live_slot)})
                    else:
                        require(action in {"install", "drill"} and not JOURNAL.exists(), "cannot_install")
                        STAGE = "preflight"
                        preflight(url)
                        result = install(url, request["meta"], action == "drill")
                    result.update(ok=True, updater_pid=os.getpid(), controller=digest(Path(__file__)))
                except Exception as error:
                    result = failure(error)
                try:
                    conn.sendall(json.dumps(result).encode() + b"\n")
                except OSError:
                    pass


def failure(error):
    raw = str(error).strip()
    if type(error) is RuntimeError and re.fullmatch(r"[a-z0-9_]+", raw):
        reason = raw
    else:
        reason = type(error).__name__
    detail = raw[:400] if raw and raw != reason else ""
    payload = {"ok": False, "stage": STAGE + "/" + reason}
    if detail:
        payload["detail"] = detail
    return payload


def resident(code, url):
    origin = PRIVATE / "origin.json"
    if not origin.exists():
        save(origin, url)
    require(read(origin) == url, "wrong_origin")
    checksum = hashlib.sha256(code).hexdigest()
    script = PRIVATE / ("controller-" + checksum + ".py")
    if not script.exists():
        with tempfile.NamedTemporaryFile(dir=PRIVATE) as out:
            out.write(code)
            out.flush()
            os.fsync(out.fileno())
            os.link(out.name, script)
            sync(PRIVATE)
    require(digest(protected(script, private=True)) == checksum, "wrong_controller")
    try:
        status = rpc({"action": "status"}, timeout=3)
        if status["controller"] == checksum:
            return status
        require(rpc({"action": "retire"}, timeout=3)["ok"], "cannot_retire_controller")
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    with (PRIVATE / "lease").open("a") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        fcntl.flock(lease, fcntl.LOCK_UN)
        with (PRIVATE / "controller.log").open("ab") as out:
            subprocess.Popen([PYTHON, "-I", "-B", script, "daemon"], cwd=ROOT, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        status = retry(lambda: rpc({"action": "status"}), 120)
    require(status["controller"] == checksum, "controller_upgrade_required")
    return status


def receive(code):
    global STAGE
    os.umask(0o077)
    try:
        request = json.loads(sys.argv[3])
        url = request.pop("url")
        if request["action"] == "check":
            result = preflight(url)
            result.update(verify_data_for_check())
            try:
                status = rpc({"action": "status"}, timeout=3)
                result.update(updater_pid=status["updater_pid"], verified=status["verified"])
            except OSError:
                result["updater_pid"] = None
            print(json.dumps({**result, "ok": True}))
            return
        STAGE = "receive"
        protected(RUN)
        PRIVATE.mkdir(mode=0o700, exist_ok=True)
        protected(PRIVATE, private=True)
        with (RUN / "release.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if request["action"] in {"recover", "rollback"}:
                require((PRIVATE / "origin.json").is_file(), "no_existing_controller")
                resident(code, url)
                print(json.dumps(rpc(request)))
                return
            expected = request["meta"]["release"]["artifact_sha256"]
            require(re.fullmatch("[a-f0-9]{64}", expected), "invalid_checksum")
            archive = PRIVATE / (expected + ".tar")
            started = time.monotonic()
            with tempfile.NamedTemporaryFile(dir=PRIVATE) as data:
                while block := sys.stdin.buffer.read(1024 * 1024):
                    data.write(block)
                    require(data.tell() <= MAX_BYTES, "oversized_archive")
                data.seek(0)
                require(hashlib.file_digest(data, "sha256").hexdigest() == expected, "wrong_archive")
                if not archive.exists():
                    os.fsync(data.fileno())
                    os.link(data.name, archive)
                    sync(PRIVATE)
            require(digest(archive) == expected, "source_corrupt")
            upload_time = time.monotonic() - started
            STAGE = "controller"
            status = resident(code, url)
            result = rpc(request)
            result["receive_seconds"] = upload_time
            if result["ok"]:
                live = rpc({"action": "status"})
                require(live["verified"] and result["current"] == live["current"] == read(RUN / "status.json")["current"]
                        and status["updater_pid"] == live["updater_pid"] == result["updater_pid"],
                        "controller_receipt_mismatch")
        print(json.dumps(result))
    except Exception as error:
        print(json.dumps(failure(error)))


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["app"]:
        serve_app()
    elif sys.argv[1:] == ["daemon"]:
        daemon()
