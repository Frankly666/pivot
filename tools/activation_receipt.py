"""Private activation evidence for one existing, verified installation."""

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

FIELDS = {"v", "home", "profile", "profile_sha256", "slot", "feed_sha256",
          "base_sha256", "key_sha256", "version", "sequence", "build_id", "database_id", "internal_url"}


@contextlib.contextmanager
def lease(home, source):
    source.private_root(home)
    fd = os.open(home / "instance.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        mode = os.fstat(fd)
        source.require(stat.S_ISREG(mode.st_mode) and mode.st_uid == os.getuid()
                       and mode.st_nlink == 1 and not mode.st_mode & 0o077, "Untrusted instance lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii")


def seal_pending(ticket, record):
    # Authenticate every byte of the parent-approved decision, not just the
    # ticket itself. The single-use key only crosses an inherited pipe.
    tag = hmac.digest(ticket, b"pivot-pending-v1:" + encode(record), "sha256").hex()
    return encode(record | {"tag": tag})


def pending_target(source, doc, ticket):
    tag = doc.get("tag")
    record = {k: v for k, v in doc.items() if k != "tag"}
    source.require(doc.get("state") == "switch-pending" and type(tag) is str and source.HEX.fullmatch(tag)
                   and hmac.compare_digest(encode(doc), seal_pending(ticket, record))
                   and record["issued"] <= time.time() < record["expires"],
                   "Switch startup is not authorized or expired")
    return record["target"]


def replace(home, name, raw):
    """Replace one owner record under the instance lease. Never undo a rename."""
    dir_fd = os.open(home, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        with tempfile.NamedTemporaryFile(dir=home, prefix=".switch-", delete=False) as stream:
            path = Path(stream.name)
            try:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(path, home / name)
                os.fsync(dir_fd)
            finally:
                path.unlink(missing_ok=True)
    finally:
        os.close(dir_fd)


def commit(home, data):
    """Publish a fully written activation, never replacing an earlier one."""
    dir_fd = os.open(home, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    target = home / "active.json"
    tmp = None
    linked = False
    try:
        fd, path = tempfile.mkstemp(prefix=".activation-", dir=home)
        tmp = Path(path)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encode(data))
            stream.flush()
            os.fsync(stream.fileno())
        os.link(tmp, target, follow_symlinks=False)
        linked = True
        tmp.unlink()
        os.fsync(dir_fd)
    except BaseException:
        if linked:
            target.unlink(missing_ok=True)
        raise
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        os.close(dir_fd)


def inspect(launch, source, home, key, base_sha, *, ticket=None):
    home = source.private_root(home)
    doc = source.canonical(launch.read_private(home / "active.json", 16384, source))
    if ticket is not None:
        doc = pending_target(source, doc, ticket)
    else:
        source.require(doc.get("state") != "switch-pending",
                       "Switch pending: inspect the instance before recovery; do not resume the old build")
    source.require(doc.keys() == FIELDS and source.positive(doc["v"], 1) and doc["home"] == str(home),
                   "Activation belongs to a different installation")
    source.require(type(doc["profile"]) is str and
                   re.fullmatch(r"instance-[a-f0-9]{24}/web.json", doc["profile"]) and
                   type(doc["slot"]) is str and re.fullmatch(r"versions/inactive-[A-Za-z0-9_-]{1,64}", doc["slot"]),
                   "Invalid active paths")
    source.require(all(type(doc[k]) is str and source.HEX.fullmatch(doc[k]) for k in
                       ("profile_sha256", "feed_sha256", "base_sha256", "key_sha256"))
                   and type(doc["database_id"]) is str and re.fullmatch(r"[0-9]{10,20}", doc["database_id"])
                   and type(doc["internal_url"]) is str and source.positive(doc["sequence"])
                   and type(doc["build_id"]) is str and re.fullmatch("[0-9a-f]{40}", doc["build_id"])
                   and doc["base_sha256"] == base_sha and doc["key_sha256"] == hashlib.sha256(key).hexdigest(),
                   "Activation trust pins do not match")
    source.version(doc["version"])
    profile, slot = home / doc["profile"], home / doc["slot"]
    profile_bytes = launch.read_private(profile, 4096, source)
    source.require(hashlib.sha256(profile_bytes).hexdigest() == doc["profile_sha256"],
                   "Activated instance profile changed")
    return doc, profile, slot
