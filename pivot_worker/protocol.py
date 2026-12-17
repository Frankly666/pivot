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

    def _request(self, method: str, path: str, body: bytes = b"", extra_headers: dict[str, str] | None = None, *, sign: bool = True, timeout: float | None = None) -> tuple[int, bytes]:
        url = f"{self.base_url}{path}"
        headers = self._signed_headers(method, path.split("?", 1)[0], body, extra_headers) if sign else dict(extra_headers or {})
        req = urllib.request.Request(url, data=body if method in {"POST", "PUT"} else None, headers=headers, method=method)
        try:
            budget = min(self.timeout, timeout) if timeout else self.timeout
            if path.endswith('/terminals/sync'):
                budget = min(budget, 2.0)
            with urllib.request.urlopen(req, timeout=budget) as resp:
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

    def claim(self, free_slots: int, labels: dict[str, Any], executors: list[dict[str, Any]], *, wait_s: int = 0, capabilities: dict[str, bool] | None = None,
              pinned_repos: dict[str, str] | None = None) -> dict[str, Any] | None:
        from pivot_worker.config import advertised_capabilities
        labels = {**labels, 'coordinator_v1': True, 'skill_context': True,
                  'capability_env': advertised_capabilities()}
        path = "/api/v1/worker/claim"
        claim = {"free_slots": free_slots, "labels": labels, "executors": executors, "capabilities": capabilities or {}}
        if pinned_repos:
            claim["pinned_repos"] = pinned_repos
        body = json.dumps(claim, separators=(",", ":")).encode("utf-8")
        headers = self._signed_headers("POST", path, body, {"Content-Type": "application/json"})
        url = f"{self.base_url}{path}?wait_s={wait_s}" if wait_s > 0 else f"{self.base_url}{path}"
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            if resp.status == 204:
                return None
            return json.loads(resp.read().decode("utf-8"))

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

    def stage_git_snapshot(self, data: bytes, *, job: dict[str, Any], lease_token: str) -> None:
        digest = hashlib.sha256(data).hexdigest()
        status, _ = self._request("PUT", f"/api/v1/worker/jobs/{job['job_id']}/git-snapshots/{digest}", data,
                                  {"Content-Type": "application/json", "X-Pivot-Lease": lease_token,
                                   "X-Pivot-Fence": str(job["fencing_token"])}, timeout=3.0)
        if status != 204:
            raise RuntimeError("Git evidence was not accepted for staging")

    def sync_terminals(self, frames_out: list[dict[str, Any]], acks: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        """Outbound terminal frame channel; works with no active Job."""
        body = json.dumps({"frames_out": frames_out, "acks": acks or []}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        status, raw = self._request("POST", "/api/v1/worker/terminals/sync", body, {"Content-Type": "application/json"})
        if status == 401:
            raise RuntimeError(f"terminal sync unauthorized {status}")
        if status >= 400:
            return None
        return json.loads(raw.decode("utf-8"))

    def fetch_skill(self, ref: dict[str, Any]) -> bytes:
        """A skill's text, by the digest frozen in the job envelope; the digest is verified by the caller."""
        status, raw = self._request("GET", f"/api/v1/worker/artifacts/{ref['sha256']}.blob")
        if status != 200:
            raise RuntimeError(f"skill download denied ({status}): {ref.get('slug')}")
        return raw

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
