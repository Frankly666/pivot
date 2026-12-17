"""Live write admission reads controller-owned state and a real PostgreSQL advisory lock."""
import asyncio
from dataclasses import dataclass
import hashlib
import json
import os
import re
import stat

from sqlalchemy import text

from .manifest import UpdateError, strict_object, token

FENCE_ID = 301330127
PHASES = {"active", "draining", "frozen", "maintenance"}


@dataclass(frozen=True)
class Admission:
    install_id: str
    build_id: str
    boot_id: str
    phase: str
    version: str
    schema: str


def fence_key(installation):
    return int.from_bytes(hashlib.sha256(token(installation).encode()).digest()[:4], "big", signed=True)


def read_admission(path, uid):
    parent = path.parent
    props = parent.stat()
    if (not path.is_absolute() or parent.resolve(strict=True) != parent
            or props.st_uid != uid or props.st_mode & 0o022):
        raise UpdateError("unprotected update admission directory")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) not in {0o600, 0o640} or not 0 < info.st_size <= 4096):
                raise UpdateError("unprotected update admission")
            value = Admission(**json.loads(os.read(fd, 4097), object_pairs_hook=strict_object))
        finally:
            os.close(fd)
        token(value.install_id)
        token(value.build_id)
        token(value.version)
        token(value.schema)
        if value.phase not in PHASES or not re.fullmatch(r"[0-9a-f]{32}", value.boot_id):
            raise UpdateError("invalid release phase")
        return value
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise UpdateError("unreadable release admission") from exc


class WriteFence:
    def __init__(self, path, uid, expected):
        self.path, self.uid, self.expected = path, uid, expected
        self.key = fence_key(expected.install_id)

    @property
    def phase(self):
        try:
            read = read_admission(self.path, self.uid)
            if (read.install_id, read.build_id, read.boot_id) == (
                    self.expected.install_id, self.expected.build_id, self.expected.boot_id):
                return read.phase
        except (OSError, UpdateError):
            pass
        return "frozen"

    @property
    def writes_enabled(self):
        return self.phase in {"active", "draining"}

    @property
    def claims_enabled(self):
        return self.phase == "active"

    def guard(self, db):
        from pivot_ledger.types import LedgerError
        if not self.writes_enabled or not db.execute(
            text("SELECT pg_try_advisory_xact_lock_shared(:namespace, :key)"),
            {"namespace": FENCE_ID, "key": self.key},
        ).scalar_one() or not self.writes_enabled:
            raise LedgerError("update_quiesced", "更新期间暂不能写入。", status=503)

    async def wait_active(self):
        while self.phase != "active":
            await asyncio.sleep(.15)
