"""Pure-stdlib HMAC HTTP client for /api/v1/worker/* wire protocol (03 §5)."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import tarfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class WorkerHttpClient:
    """Zero-dependency HTTP+HMAC client talking only to /api/v1/worker/*."""

    def __init__(self, base_url: str, worker_id: str = "", secret: str = "", timeout: float = 35.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.worker_id = worker_id
        self.secret = secret
        self.timeout = timeout

    def _signed_headers(self, method: str, path: str, body: bytes, extra: dict[str, str] | None = None) -> dict[str, str]:
        ts = str(int(time.time()))
        nonce = uuid.uuid4().hex[:16]
        body_hash = hashlib.sha256(body).hexdigest()
        msg = f"{method}|{path.split('?', 1)[0]}|{ts}|{nonce}|{body_hash}".encode("utf-8")
        sig = hmac.new(self.secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        headers = {
            "X-Pivot-Worker": self.worker_id,
            "X-Pivot-Nonce": nonce,
            "X-Pivot-Timestamp": ts,
            "X-Pivot-Signature": sig,
        }
        if extra:
            headers.update(extra)
        return headers

    def _request(self, method: str, path: str, body: bytes = b"", extra_headers: dict[str, str] | None = None, *, sign: bool = True) -> tuple[int, bytes]:
        url = f"{self.base_url}{path}"
        headers = self._signed_headers(method, path.split("?", 1)[0], body, extra_headers) if sign else dict(extra_headers or {})
        req = urllib.request.Request(url, data=body if method in {"POST", "PUT"} else None, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return int(resp.status), resp.read()
        except urllib.error.HTTPError as exc:
            return int(exc.code), exc.read()

    def enroll(self, join_code: str, name: str, labels: dict[str, Any], capacity: int) -> tuple[str, str]:
        body = json.dumps({"join_code": join_code, "name": name, "labels": labels, "capacity": capacity}).encode("utf-8")
        status, raw = self._request("POST", "/api/v1/worker/enroll", body, {"Content-Type": "application/json"}, sign=False)
        if status >= 400:
            raise RuntimeError(f"enroll failed {status}: {raw.decode('utf-8', 'ignore')}")
        data = json.loads(raw.decode("utf-8"))
        self.worker_id = str(data["worker_id"])
        self.secret = str(data["secret"])
        return self.worker_id, self.secret

    def claim(self, free_slots: int, labels: dict[str, Any], executors: list[dict[str, Any]], *, wait_s: int = 0) -> dict[str, Any] | None:
        path = "/api/v1/worker/claim"
        body = json.dumps({"free_slots": free_slots, "labels": labels, "executors": executors}, separators=(",", ":")).encode("utf-8")
        headers = self._signed_headers("POST", path, body, {"Content-Type": "application/json"})
        url = f"{self.base_url}{path}?wait_s={wait_s}" if wait_s > 0 else f"{self.base_url}{path}"
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            if resp.status == 204:
                return None
            return json.loads(resp.read().decode("utf-8"))

    def get_profile(self, tool_class: str) -> dict[str, Any] | None:
        """The control plane's profile for one tool class (ADR §1.1); None when the endpoint is absent (old control plane)."""
        path = f"/api/v1/worker/profile?class={tool_class}"
        status, raw = self._request("GET", path)
        if status == 404:
            return None
        if status >= 400:
            raise RuntimeError(f"get_profile failed {status}: {raw.decode('utf-8', 'ignore')}")
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None

    def credential_status(self) -> int:
        """HTTP status of a signed read of a non-existent artifact: 401/403 means the control plane rejects this credential.

        It exists on every control-plane version, so it answers "is my credential still accepted?" without W-1.
        """
        status, _ = self._request("GET", "/api/v1/worker/artifacts/" + "0" * 64)
        return status

    def health(self) -> tuple[int, str]:
        """Unsigned reachability probe of the control plane; returns (status, first 200 chars of the body)."""
        status, raw = self._request("GET", "/api/health", sign=False)
        return status, raw.decode("utf-8", "ignore")[:200]

    def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
        body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        status, raw = self._request("POST", "/api/v1/worker/events", body, {"Content-Type": "application/json", "X-Pivot-Lease": lease_token})
        if status >= 400:
            raise RuntimeError(f"send_event failed {status}: {raw.decode('utf-8', 'ignore')}")
        return json.loads(raw.decode("utf-8"))

    def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
        from urllib.parse import quote
        digest = hashlib.sha256(data).hexdigest()
        status, raw = self._request(
            "PUT",
            f"/api/v1/worker/artifacts/{digest}",
            data,
            {"X-Pivot-Job": job_id, "X-Pivot-Lease": lease_token, "X-Pivot-Kind": kind, "X-Pivot-Title": quote(title, safe="")},
        )
        if status >= 400:
            raise RuntimeError(f"upload_artifact failed {status}: {raw.decode('utf-8', 'ignore')}")
        return json.loads(raw.decode("utf-8"))

    def ensure_plugin_cached(self, name: str, sha256_val: str, bundle_uri: str, cache_root: Path) -> Path | None:
        if not name or not sha256_val or not bundle_uri:
            return None
        target = cache_root / name / sha256_val
        if target.is_dir():
            return target
        status, raw = self._request("GET", bundle_uri)
        if status != 200:
            return None
        target.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
            tf.extractall(target, filter="data")
        return target
