"""Kernel peer identity from the accepted owner socket, never from request headers."""
from __future__ import annotations

import socket
import struct
import sys

from uvicorn.protocols.http.h11_impl import H11Protocol

_MARK = object()
_CREDENTIALS = struct.Struct("3i")


def peer_uid(scope):
    value = scope.get("pivot.intranet_peer")
    if isinstance(value, tuple) and len(value) == 2 and value[0] is _MARK and type(value[1]) is int:
        return value[1]
    return None


def _accepted_uid(sock, path):
    if sock is None or sock.family != socket.AF_UNIX:
        return None
    try:
        if sock.getsockname() != path:
            return None
        if sys.platform == "darwin":
            # Darwin xucred starts with the version and the peer's effective UID.
            raw = sock.getsockopt(0, socket.LOCAL_PEERCRED, 128)
            version, uid = struct.unpack_from("=II", raw)
            return uid if version == 0 and uid < 2**31 else None
        raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _CREDENTIALS.size)
        pid, uid, gid = _CREDENTIALS.unpack(raw)
        if pid > 0 and uid >= 0 and gid >= 0:
            return uid
    except (OSError, struct.error):
        pass
    return None


def owner_transport(path):
    """Mark only requests on the exact socket accepted by this listener."""
    supported = (sys.platform == "linux" and hasattr(socket, "SO_PEERCRED")
                 or sys.platform == "darwin" and hasattr(socket, "LOCAL_PEERCRED"))
    if not supported or not path.startswith("/"):
        raise ValueError("内网入口需要支持已连接端身份的 Unix 套接字。")

    class OwnerPeerHTTP(H11Protocol):
        def connection_made(self, transport):
            uid = _accepted_uid(transport.get_extra_info("socket"), path)
            if uid is not None:
                app = self.app

                async def identified(scope, receive, send):
                    return await app(dict(scope, **{"pivot.intranet_peer": (_MARK, uid)}), receive, send)

                self.app = identified
            super().connection_made(transport)

    return OwnerPeerHTTP
