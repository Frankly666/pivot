"""Owner-only, stopped-instance switch between signed frontend builds.

The instance lock spans planning/confirmation and the selected Web process.
A pending active.json deliberately fails the old activation schema: after this
point the new service may have written to PostgreSQL. Never resume the old slot.
"""
import hashlib
import os
import re
import secrets
import stat
import sys
import time
from pathlib import Path

from . import activation_receipt as receipts
from .first_install import child_command, web_entry

TTL = 300
PLAN = "switch-plan.json"
INDEX = "frontend/dist/index.html"
COMPAT = "pivot_app/release_compat.json"
NOTES = "pivot_app/release_notes.json"
ASSET = re.compile(r"frontend/dist/assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,149}\.(?:js|css|svg|png|woff2?)")
CONTRACT = {"schema": "0002", "worker_protocol": 1, "updater_protocol": 1}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def details(source, payload, manifest, *, installed=False):
    files = manifest["files"]
    source.require(all(manifest[k] == v for k, v in CONTRACT.items()), "Unsupported schema or protocol")
    source.require((payload / INDEX).stat().st_size <= 128 * 1024, "Unexpected Web entry size")
    entry, asset = web_entry((payload / INDEX).read_bytes(), files)
    wanted = dict(CONTRACT, v=1, build_id=manifest["build_id"], entry=entry,
                  entry_sha256=files[asset], index_sha256=files[INDEX],
                  status="reviewed", upgrade="frontend-only", initial_install_only=False)
    allowed = [receipts.encode(wanted)]
    if installed:
        allowed.extend(receipts.encode(wanted | dict(status=status, upgrade="blocked", initial_install_only=True))
                       for status in ("reviewed", "unreviewed"))
    source.require((payload / COMPAT).read_bytes() in allowed, "No exact frontend compatibility approval")
    notes = source.canonical((payload / NOTES).read_bytes())
    source.require(notes.keys() == {"v", "build_id", "title", "summary"} and source.positive(notes["v"], 1)
                   and notes["build_id"] == manifest["build_id"]
                   and all(type(notes[k]) is str and notes[k].strip() and notes[k].isprintable()
                           and len(notes[k]) <= cap for k, cap in (("title", 160), ("summary", 2048))),
                   "Invalid signed release notes")
    return wanted, notes


def compare(source, installed, updated):
    previous, latest = installed[1], updated[1]
    source.require(source.version(latest["version"]) > source.version(previous["version"])
                   and latest["sequence"] > previous["sequence"] and latest["build_id"] != previous["build_id"],
                   "Expected a strictly newer, distinct build")
    before, _ = details(source, *installed, installed=True)
    after, notes = details(source, *updated)
    old, new = previous["files"], latest["files"]
    changed = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
    source.require(INDEX in changed and before["entry"] != after["entry"]
                   and before["entry_sha256"] != after["entry_sha256"]
                   and all(ASSET.fullmatch(n) for n in changed - {INDEX, COMPAT, NOTES}),
                   "Expected only a new frontend and reviewed sidecars")
    return notes


def check_db(log, root, payload, database_url):
    # Use only the previously activated schema. No migration, recovery or
    # target import in this process. Keep libpq settings out of the shell.
    code = """
import sys
from pathlib import Path
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
root, payload, head = sys.argv[1:]
sys.path.insert(0, payload)
import pivot_ledger.schema as schema
if Path(schema.__file__) != Path(payload) / "pivot_ledger/schema.py":
    raise RuntimeError("Wrong schema source")
if ScriptDirectory(str(Path(root) / "migrations")).get_current_head() != head:
    raise RuntimeError("Unexpected migration head")
db = create_engine(sys.stdin.read(), connect_args={"hostaddr":"127.0.0.1", "connect_timeout":3,
                                                   "options":"-c default_transaction_read_only=on"})
with db.connect() as conn:
    state = conn.exec_driver_sql("SELECT current_database(), current_user, current_setting('transaction_read_only')")
    if tuple(state.one()) != (db.url.database, db.url.username, "on"):
        raise RuntimeError("Wrong database, owner or transaction mode")
    context = MigrationContext.configure(conn)
    if context.get_current_heads() != (head,) or compare_metadata(context, schema.Base.metadata):
        raise RuntimeError("Database revision or tables differ; no automatic migration")
"""
    child_command([sys.executable, "-I", "-B", "-c", code, str(root), str(payload), CONTRACT["schema"]],
                  log=log, secret=database_url.encode())


def sync_slot(slot):
    # Stage only guarantees an atomic rename. Persist the selected tree and
    # its parent directory before committing any reference to this slot.
    def sync(path, flags):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | flags)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def fail(error):
        raise error

    for root, _, files in os.walk(slot / "payload", topdown=False, onerror=fail):
        for name in files:
            sync(Path(root, name), 0)
        sync(root, os.O_DIRECTORY)
    sync(slot / "feed.json", 0)
    sync(slot, os.O_DIRECTORY)
    sync(slot.parent, os.O_DIRECTORY)


def proof(ticket, pid, target):
    return hashlib.sha256(ticket + str(pid).encode() + receipts.encode(target)).digest()


def read_ticket(source, fd):
    source.require(stat.S_ISFIFO(os.fstat(fd).st_mode), "Use the switching controller")
    ticket = os.read(fd, 32)
    os.close(fd)
    source.require(len(ticket) == 32, "Missing single-use launch ticket")
    return ticket


class Change:
    def __init__(self, launch, source, home, active, installed, key, base, *, slot, feed, confirm):
        self.launch, self.source, self.home = launch, source, home
        self.active, self.key, self.base = active, key, base
        self.prior = digest(receipts.encode(active))
        self.confirm = confirm
        if confirm is not None:
            self.plan = source.canonical(launch.read_private(home / PLAN, 4096, source))
            self.recheck()
            slot, feed = self.plan["slot"], self.plan["feed_sha256"]
        source.require(type(slot) is str and re.fullmatch(r"inactive-[A-Za-z0-9_-]{1,64}", slot)
                       and type(feed) is str and source.HEX.fullmatch(feed), "Specify an inactive slot and feed digest")
        self.slot = home / "versions" / slot
        self.payload, self.manifest = launch.selected(source, self.slot, key, feed, base)
        self.notes = compare(source, installed, (self.payload, self.manifest))
        self.target = active | {"slot": "versions/" + slot, "feed_sha256": feed,
                                **{k: self.manifest[k] for k in ("version", "sequence", "build_id")}}
        if confirm is None:
            self.plan = dict(v=1, slot=slot, feed_sha256=feed, prior_sha256=self.prior, nonce=secrets.token_hex(32))

    def preview(self):
        self.verify_channel()
        self.plan["issued"] = int(time.time())
        raw = receipts.encode(self.plan)
        receipts.replace(self.home, PLAN, raw)
        return dict(state="confirmation-required", current=self.active["version"], version=self.target["version"],
                    build_id=self.target["build_id"], sequence=self.target["sequence"], notes=self.notes,
                    scope="frontend-only", recovery="manual after target startup", **self.plan,
                    expires=self.plan["issued"] + TTL, challenge=digest(raw))

    def verify_channel(self):
        source = self.source
        raw, latest, newer = source.discover(
            self.key, self.active["version"], self.active["sequence"], self.active["build_id"])
        source.require(newer and digest(raw) == self.target["feed_sha256"],
                       "The staged target is not the current signed stable build")
        source.release_asset(latest)
        source.valid_now(latest)

    def recheck(self):
        p = self.plan
        self.source.require(p.keys() == {"v", "slot", "feed_sha256", "prior_sha256", "issued", "nonce"}
                            and self.source.positive(p["v"], 1) and self.source.positive(p["issued"])
                            and p["issued"] <= time.time() < p["issued"] + TTL
                            and p["prior_sha256"] == self.prior and digest(receipts.encode(p)) == self.confirm
                            and digest(self.launch.read_private(self.home / "active.json", 4096, self.source))
                            == self.prior, "Switch confirmation expired or does not match this activation")

    def fence(self, stack):
        sync_slot(self.slot)
        self.recheck()
        self.verify_channel()
        self.recheck()
        self.source.valid_now(self.manifest)
        self.ticket = secrets.token_bytes(32)
        ticket_fd, sender = os.pipe()
        stack.callback(os.close, ticket_fd)
        with os.fdopen(sender, "wb") as pipe:
            pipe.write(self.ticket)
        self.reader, reply_fd = os.pipe()
        stack.callback(os.close, self.reader)
        stack.callback(os.close, reply_fd)
        os.set_blocking(self.reader, False)
        self.pending = receipts.seal_pending(self.ticket, dict(
            v=1, state="switch-pending", prior=self.active, prior_sha256=self.prior,
            target=self.target, challenge=self.confirm, issued=self.plan["issued"], expires=self.plan["issued"] + TTL))
        receipts.replace(self.home, "active.json", self.pending)
        return ticket_fd, reply_fd

    def promote(self, web, database):
        expected = proof(self.ticket, web.pid, self.target)
        self.source.require(os.read(self.reader, 33) == expected, "Missing selected runtime identity")
        self.launch.selected(self.source, self.slot, self.key, self.target["feed_sha256"], self.base)
        self.source.require(self.launch.read_private(self.home / "active.json", 16384, self.source) == self.pending
                            and digest(self.launch.read_private(self.home / self.target["profile"], 4096,
                                                                self.source)) == self.target["profile_sha256"]
                            and database.poll() is None and web.poll() is None,
                            "Pending switch or selected instance changed")
        receipts.replace(self.home, "active.json", receipts.encode(self.target))
