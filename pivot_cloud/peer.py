# fmt: off
from __future__ import annotations
import socket, struct, sys
from uvicorn.protocols.http.h11_impl import H11Protocol
_MARK=object()
_CREDENTIALS=struct.Struct("3i")

def peer_uid(scope):
    value=scope.get("pivot.intranet_peer")
    return value[1] if isinstance(value,tuple) and len(value)==2 and value[0] is _MARK and type(value[1]) is int else None

def _accepted_uid(sock,path):
    if sock is None or sock.family!=socket.AF_UNIX: return None
    try:
        if sock.getsockname()!=path: return None
        if sys.platform=="darwin":
            version,uid=struct.unpack_from("=II",sock.getsockopt(0,socket.LOCAL_PEERCRED,128))
            return uid if version==0 and uid<2**31 else None
        pid,uid,gid=_CREDENTIALS.unpack(sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,_CREDENTIALS.size))
        return uid if pid>0 and uid>=0 and gid>=0 else None
    except (OSError,struct.error): return None

def owner_transport(path):
    supported=sys.platform=="linux" and hasattr(socket,"SO_PEERCRED") or sys.platform=="darwin" and hasattr(socket,"LOCAL_PEERCRED")
    if not supported or not path.startswith("/"): raise ValueError("内网入口需要支持已连接端身份的 Unix 套接字。")
    class OwnerPeerHTTP(H11Protocol):
        def connection_made(self,transport):
            uid=_accepted_uid(transport.get_extra_info("socket"),path)
            if uid is not None:
                app=self.app
                async def identified(scope,receive,send):
                    return await app({**scope,"pivot.intranet_peer":(_MARK,uid)},receive,send)
                self.app=identified
            super().connection_made(transport)
    return OwnerPeerHTTP
