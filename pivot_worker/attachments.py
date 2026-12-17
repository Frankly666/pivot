"""Lease-scoped private attachment downloads for one isolated Job."""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from pivot_worker.protocol import WorkerHttpClient

_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "text/plain": ".txt", "text/markdown": ".md"}


def download_attachment(client: WorkerHttpClient, handle: str, job: dict[str, Any]) -> bytes:
    from urllib.parse import quote, urlencode
    path = f"/api/v1/worker/attachments/{quote(handle, safe='')}"
    query = urlencode({"job_id": job["job_id"], "fencing_token": job["fencing_token"]})
    status, data = client._request("GET", f"{path}?{query}", extra_headers={"X-Pivot-Lease": str(job.get("lease_token") or "")})
    if status != 200:
        raise RuntimeError(f"attachment download denied ({status})")
    return data


def materialize_attachments(client: WorkerHttpClient, job: dict[str, Any], root: Path) -> Path | None:
    refs = list(job.get("attachments") or [])
    if not refs:
        return None
    job_id = re.sub(r"[^a-zA-Z0-9_-]", "-", str(job.get("job_id") or "job"))[:64]
    directory = (root / "attachments" / job_id).resolve()
    if root.resolve() not in directory.parents:
        raise RuntimeError("invalid attachment directory")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory.chmod(0o700)
    for index, ref in enumerate(refs):
        handle = str(ref.get("handle") or "")
        if not re.fullmatch(r"att_[A-Za-z0-9_-]{32}", handle):
            raise RuntimeError("invalid attachment handle")
        data = download_attachment(client, handle, job)
        suffix = _EXTENSIONS.get(str(ref.get("media_type") or ""))
        if suffix is None:
            raise RuntimeError("unsupported attachment media type")
        destination = directory / f"input-{index + 1}{suffix}"
        if destination.is_symlink() or destination.exists() and not destination.is_file():
            raise RuntimeError("unsafe attachment destination")
        if len(data) > 8 * 1024 * 1024 or len(data) != int(ref.get("size", -1)) or hashlib.sha256(data).hexdigest() != ref.get("digest"):
            raise RuntimeError("attachment integrity failure")
        # A retry can encounter a prior 0400 input. Replace atomically, never
        # reopen that inode for writing or change its permissions in place.
        fd, temp = tempfile.mkstemp(dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                os.fchmod(stream.fileno(), 0o400)
            os.replace(temp, destination)
        finally:
            Path(temp).unlink(missing_ok=True)
        if hashlib.sha256(data).digest() != hashlib.sha256(destination.read_bytes()).digest():
            raise RuntimeError("attachment integrity failure")
    return directory
