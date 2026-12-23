"""Cloud V1 startup. Only the installer owns listeners; this module never binds public TCP."""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import socket
import stat
from pathlib import Path

import uvicorn

from pivot_app.main import AppSettings, create_app
from pivot_app.feedback.github import valid_repository
from pivot_cloud.gateway import Gateway
from pivot_cloud.peer import owner_transport


def _sockets(unix_socket, config):
    worker = config["worker_socket"]
    if (unix_socket.family != socket.AF_UNIX or not unix_socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            or worker.family != socket.AF_INET or worker.getsockname() != ("127.0.0.1", config["port"])
            or not worker.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
        raise ValueError("需要独立的本机 Worker 监听与受保护的 Unix 入口")
    uds = unix_socket.getsockname()
    info = Path(uds).lstat()
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) not in {0o600, 0o660}):
        raise ValueError("云端入口文件属主或权限不正确")
    return uds, worker


def _feedback_config(config):
    repository = config.get("feedback_repository", "")
    if type(repository) is not str or (repository and not valid_repository(repository)):
        raise ValueError("反馈仓库配置无效")
    publish = config.get("feedback_publish", bool(repository))
    if type(publish) is not bool or publish != bool(repository):
        raise ValueError("反馈发布开关与仓库配置不一致")
    return repository, publish


async def _run(server, sockets, children, app, release_fence=None, start_sibling=None):
    async def monitor():
        resumed = False
        try:
            while not server.should_exit:
                if any(child.poll() is not None for child in children):
                    raise RuntimeError("云端私有依赖异常退出")
                if server.started and not resumed and (release_fence is None or release_fence.claims_enabled):
                    if start_sibling is not None:
                        children.append(start_sibling())
                    await app.state.cloud_business.resume()
                    app.state.release_sibling_ready = True
                    resumed = True
                await asyncio.sleep(.25)
        finally:
            server.should_exit = True

    watcher = asyncio.create_task(monitor())
    try:
        await server.serve(sockets=sockets)
    finally:
        server.should_exit = True
        if not watcher.done():
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
        else:
            watcher.result()


def serve(unix_socket, public_origin, database, gateway, backend, state, root, config, derive,
          pg_process, magpie_process, *, release_control=None, release_fence=None, release_profile=None,
          start_sibling=None):
    from pivot_app.cloud_business import CLOUD_ROUTES, register_cloud_business

    uds, worker = _sockets(unix_socket, config)
    mode = config.get("mode", "cloud")
    if mode not in ("cloud", "intranet-http"):
        raise ValueError("未批准的远程服务模式")
    ingress = config.get("ingress_uid")
    if (mode == "intranet-http" and (type(ingress) is not int or ingress <= 0)
            or mode == "cloud" and ingress is not None):
        raise ValueError("内网 HTTP 必须显式指定独立的批准入口身份")
    if (not re.fullmatch(r"[0-9a-f]{32}", config["instance_id"])
            or not re.fullmatch(r"[a-zA-Z0-9.+_-]{1,100}", config["version"])):
        raise ValueError("发布版本或实例标识无效")
    feedback_repository, feedback_publish = _feedback_config(config)
    settings = AppSettings(
        # Signed Python modules already came from the selected slot. Original
        # prompts, plugins, capabilities and state keep their normal base.
        root_dir=release_profile.app_base / "app" if release_profile is not None else root,
        port=config["port"], database_url=database, use_fake_router=False,
        admin_token=secrets.token_urlsafe(32), router_model="", coding_projects={},
        terminal_cookie=(state / "owner.key").read_text().strip(), cloud_origin=public_origin,
        intranet_ingress_uid=ingress, owner_workbench=bool(config.get("owner_workbench", False)),
        model_gateway_url=gateway, model_api_key=(state / "gateway.key").read_text().strip(),
        model_console_backend=backend, model_console_key_file=str(state / "console.key"),
        artifacts_dir=state / "blobs", attachments_dir=state / "attachments",
        feedback_repository=feedback_repository, feedback_publish=feedback_publish,
    )
    app = create_app(settings, release_control=release_control, release_fence=release_fence)
    app.state.release_profile = release_profile
    register_cloud_business(app, settings=settings, state=state, config=config,
                            catalog=app.state.model_catalog)
    routes = CLOUD_ROUTES
    if ingress is not None:
        from pivot_app.first_run import ROUTES, register
        register(app, settings, config["instance_id"])
        routes = (*routes, *ROUTES)
    edge = Gateway(app, config, derive, uds, routes, web_root=root,
                   owner_state=state if ingress is not None else None)
    server = uvicorn.Server(uvicorn.Config(
        edge, interface="asgi3", proxy_headers=False, access_log=False, server_header=False, log_level="warning",
        timeout_graceful_shutdown=10, lifespan="on", ws="none",
        http=owner_transport(uds) if ingress is not None else "auto",
    ))
    children = [pg_process] + ([magpie_process] if magpie_process is not None else [])
    asyncio.run(_run(server, [unix_socket, worker], children, app, release_fence, start_sibling))
