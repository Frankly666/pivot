"""Single-owner access for the dedicated intranet socket.

The launcher already holds state/.lock exclusively. Recovery takes the same
lock offline. A pairing code can only be generated with the server's owner key.
"""
from __future__ import annotations

import asyncio
from collections import deque
import fcntl
import hashlib
import hmac
import json
import os
import re
from pathlib import Path
import secrets
import stat
import tempfile
from time import monotonic, time

if __name__ != "__main__":
    from starlette.responses import JSONResponse, Response
    from .auth import Device, LIFETIME

COOKIE = "pivot_owner"
TRUST = 30 * 86400
ENDPOINT = "/pivot2/access"


def _derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                          n=131072, r=8, p=1, dklen=32, maxmem=192 << 20).hex()


def _digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def _read(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise PermissionError("需要服务账号所有的私有文件")
        return file.read().strip()


def _save(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".access-")
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(data, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def _pending():
    return {"mode": "claim", "nonce": secrets.token_hex(16)}


def _code(key, nonce, minute):
    value = hmac.digest(key.encode(), f"pivot-pair-v1/{nonce}/{minute}".encode(), "sha256")
    return f"{minute}-{value.hex()[:12]}"


def _valid_record(data):
    def hex_field(name, size):
        value = data.get(name)
        return isinstance(value, str) and len(value) == size and re.fullmatch("[0-9a-f]+", value) is not None

    if not isinstance(data, dict) or not hex_field("nonce", 32):
        return False
    keys = set(data) - {"mode", "nonce"}
    if data.get("mode") == "password":
        return keys == {"salt", "hash"} and hex_field("salt", 32) and hex_field("hash", 64)
    if data.get("mode") == "paired" and keys:
        expires = data.get("expires")
        return (keys == {"browser", "expires"} and hex_field("browser", 64)
                and type(expires) in (int, float) and 0 < expires < 1e12)
    return data.get("mode") in ("paired", "claim") and not keys


class OwnerAccess:
    def __init__(self, state):
        self.path = state / "access.json"
        self.key = _read(state / "owner.key")
        if len(self.key) < 32:
            raise ValueError("缺少本机主人密钥")
        try:
            data = json.loads(_read(self.path))
        except FileNotFoundError:
            data = _pending()
            _save(self.path, data)
        if not _valid_record(data):
            raise ValueError("访问配置损坏，请在服务器上恢复")
        self.data = data
        self.sessions: dict[str, Device] = {}
        self.attempts = deque()
        self.lock = asyncio.Lock()

    def resolve(self, request):
        raw = request.cookies.get(COOKIE, "")
        if len(raw) != 43:
            return None
        digest = _digest(raw)
        device = self.sessions.get(digest)
        if device is None and self.data["mode"] == "paired":
            remaining = self.data.get("expires", 0) - time()
            if remaining > 0 and hmac.compare_digest(self.data.get("browser", ""), digest):
                device = self.sessions[digest] = Device("已配对", "", monotonic() + remaining)
        return device if device and device.active else None

    def _replace(self, data):
        _save(self.path, data)
        self.data = data
        for device in self.sessions.values():
            device.revoked.set()
        self.sessions.clear()

    def status(self, device):
        value = {"mode": self.data["mode"], "authorized": bool(device and device.active)}
        if value["authorized"]:
            value["workspace"] = hmac.digest(self.key.encode(), b"guide-v1", "sha256").hex()[:16]
        return JSONResponse(value)

    async def handle(self, request):
        if request.method == "GET":
            return self.status(self.resolve(request))
        if request.method != "POST" or request.headers.getlist("x-pivot-intent") != ["access"]:
            return Response(status_code=403)
        try:
            body = await request.json()
            if not isinstance(body, dict) or not all(isinstance(v, str) and len(v) <= 256 for v in body.values()):
                raise ValueError
            json.dumps(body, ensure_ascii=False).encode()
        except (ValueError, RecursionError):
            return Response(status_code=400)
        # Resolve *after* reading the body, serialize check + mutation, never
        # allow a delayed old login to mint a session after password rotation.
        async with self.lock:
            return await self._change(request, body)

    async def _change(self, request, body):
        device = self.resolve(request)
        mode = self.data["mode"]
        action = body.get("action")
        if action == "logout" and device:
            if mode == "paired":
                self._replace({"mode": "paired", "nonce": secrets.token_hex(16)})
            device.revoked.set()
            response = self.status(None)
            response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
            return response
        if (action not in ("login", "set", "skip", "pair", "disable")
                or action == "login" and mode != "password"
                or action == "pair" and mode != "paired"
                or action == "skip" and mode != "claim"
                or action == "disable" and mode != "password"
                or action in ("disable", "set") and mode != "claim" and not device):
            return Response(status_code=403)
        if action in ("disable", "skip") and body.get("risk") != "understood":
            return Response(status_code=400)
        password = body.get("password", "")
        if action == "set" and len(password.strip()) < 12:
            return Response(status_code=422)
        now = monotonic()
        while self.attempts and now - self.attempts[0] >= 60:
            self.attempts.popleft()
        if len(self.attempts) >= 8:
            return Response(status_code=429, headers={"Retry-After": "60"})
        self.attempts.append(now)
        if not await self._verify_proof(mode, action, body):
            return Response(status_code=401)
        if device and not device.active:
            return Response(status_code=403)
        return await self._issue_session(device, action, password)

    async def _verify_proof(self, mode, action, body):
        if mode == "password":
            actual = await asyncio.to_thread(_derive, body.get("current", ""), self.data["salt"])
            return hmac.compare_digest(self.data["hash"], actual)
        if mode == "claim" or action == "pair":
            code = body.get("code", "")
            minute = int(time() // 60)
            return any(hmac.compare_digest(code.encode(), _code(self.key, self.data["nonce"], m).encode())
                       for m in range(minute - 9, minute + 1))
        return True

    async def _issue_session(self, device, action, password):
        token = secrets.token_urlsafe(32)
        digest = _digest(token)
        lifetime = LIFETIME
        if action == "set":
            salt = secrets.token_hex(16)
            hashed = await asyncio.to_thread(_derive, password, salt)
            if device and not device.active:
                return Response(status_code=403)
            self._replace(dict(_pending(), mode="password", salt=salt, hash=hashed))
        elif action != "login":
            lifetime = TRUST
            self._replace(dict(_pending(), mode="paired", browser=digest, expires=time() + TRUST))
        self.attempts.clear()
        if device:
            device.revoked.set()
        self.sessions = {k: d for k, d in self.sessions.items() if d.active}
        if len(self.sessions) >= 16:
            self.sessions.pop(next(iter(self.sessions))).revoked.set()
        current = self.sessions[digest] = Device("主人", "", monotonic() + lifetime)
        response = self.status(current)
        # The approved intranet transport is HTTP inside the private tunnel.
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/", max_age=lifetime)
        return response


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["code", "recover"])
    parser.add_argument("--state", type=Path, default=Path("/srv/pivot/state"))
    args = parser.parse_args()
    state = args.state
    key = _read(state / "owner.key")
    path = state / "access.json"
    if args.action == "recover":
        if input("服务应已停止。输入 RESET 撤销全部设备并重新确认主人身份：") != "RESET":
            raise SystemExit("已取消")
        with (state / ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("服务仍在运行。请先停止 pivot2-v1，再执行恢复。") from None
            _save(path, _pending())
    data = json.loads(_read(path))
    if data["mode"] == "password":
        raise SystemExit("已有密码。忘记密码时请停服后使用 recover。")
    print("主人确认码（约 10 分钟内有效，请勿转发）", _code(key, data["nonce"], int(time() // 60)))


if __name__ == "__main__":
    main()
