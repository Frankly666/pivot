"""Explicit project selection, only in an operator's private Web instance."""

from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.requests import HTTPConnection

from pivot_app.api.handback import local_owner


def private_web(connection: HTTPConnection, settings):
    if getattr(settings, "cloud_origin", ""):
        from pivot_cloud.auth import require_cloud_owner
        return require_cloud_owner(connection, settings)
    # local_owner authenticates the cookie; API-changing requests must supply an exact Origin.
    headers = connection.headers
    host, origin = headers.get("host", ""), headers.get("origin", "")
    try:
        canonical = urlsplit("//" + host)
        expected = "https" if connection.url.scheme in ("https", "wss") else "http"
        safe_host = (
            canonical.hostname in {"127.0.0.1", "localhost"}
            and canonical.netloc == host
            and not canonical.username
            and not (canonical.path or canonical.query or canonical.fragment)
        )
    except ValueError:
        safe_host = False
    mutation = connection.scope["type"] == "websocket" or connection.scope.get("method") not in (
        "GET",
        "HEAD",
    )
    if (
        not safe_host
        or (origin and origin != expected + "://" + host)
        or (mutation and not origin)
        or "forwarded" in headers
        or any(k.startswith("x-forwarded-") for k in headers)
    ):
        raise HTTPException(403, "仅允许已配置的本机主人同源会话。")
    local_owner(connection, settings)


def choose_project(request, settings, req):
    if req.project_key is None:
        return None
    projects = getattr(settings, "coding_projects", None)
    if projects is None or req.channel != "web" or req.peer_id or req.task_ref:
        raise HTTPException(403, "仅可在私人工作台为新任务选择编程项目。")
    private_web(request, settings)
    selected = projects.get(req.project_key)
    return {"key": req.project_key, "base_sha": selected.base_sha} if selected else None
