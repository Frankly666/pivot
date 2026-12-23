"""Developer CLI for Pivot2 drop-in extensions: `./pivot plugin [new | list | doctor | reload]`."""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import re
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from pivot_app.extensions import discover_extension_dirs
from pivot_app.features import builtin_feature_plugins

ROOT = Path(__file__).resolve().parents[1]
_SLUG_RE = re.compile(r"[a-z][a-z0-9-]{1,40}")


def _pascal(slug: str) -> str:
    return "".join(part.capitalize() for part in slug.split("-") if part) + "Plugin"


def scaffold_plugin(slug: str, *, title: str | None = None, base_dir: Path | None = None) -> Path:
    if not _SLUG_RE.fullmatch(slug):
        raise ValueError(f"插件标识必须为小写字母、数字和连字符（2-41位）: {slug!r}")
    target = (base_dir or (ROOT / "extensions")) / slug
    if target.exists():
        raise FileExistsError(f"扩展目录已存在: {target}")
    target.mkdir(parents=True)
    cls_name = _pascal(slug)
    display = title or slug.replace("-", " ").title()

    (target / "plugin.toml").write_text(
        f'[plugin]\n'
        f'id = "{slug}"\n'
        f'name = "{display}"\n'
        f'version = "0.1.0"\n'
        f'description = "自定义 Pivot2 零改内核扩展"\n'
        f'enabled = true\n'
        f'backend = "backend:{cls_name}"\n'
        f'frontend = "frontend.ts"\n\n'
        f'[config.greeting]\n'
        f'type = "string"\n'
        f'label = "状态文案"\n'
        f'default = "{display} 就绪"\n\n'
        f'[config.track_events]\n'
        f'type = "bool"\n'
        f'label = "记录事件计数"\n'
        f'default = true\n',
        encoding="utf-8",
    )

    (target / "backend.py").write_text(
        f'"""Backend FeaturePlugin for {display} (auto-loaded from extensions/{slug})."""\n\n'
        f'from __future__ import annotations\n\n'
        f'from typing import Any\n\n'
        f'from pivot_app.ext_sdk import ExtensionBase, ExtensionContext\n\n\n'
        f'class {cls_name}(ExtensionBase):\n'
        f'    name = "{slug}"\n'
        f'    requires = ("user_router", "ledger")\n'
        f'    provides = ("ext:{slug}",)\n\n'
        f'    def configure(self, ctx: ExtensionContext) -> None:\n'
        f'        ctx.provide("ext:{slug}", self)\n\n'
        f'        @ctx.get("/ext/{slug}/ping")\n'
        f'        def ping() -> dict[str, Any]:\n'
        f'            return {{\n'
        f'                "ok": True,\n'
        f'                "plugin": "{slug}",\n'
        f'                "name": "{display}",\n'
        f'                "greeting": ctx.config.get("greeting", "{display} 就绪"),\n'
        f'                "hits": int(ctx.storage.get("hits", 0) or 0),\n'
        f'            }}\n\n'
        f'        def _on_turn(_event: dict[str, Any]) -> None:\n'
        f'            if not ctx.config.get("track_events", True):\n'
        f'                return\n'
        f'            hits = int(ctx.storage.get("hits", 0) or 0) + 1\n'
        f'            ctx.storage.set("hits", hits)\n\n'
        f'        ctx.on_turn_post_commit(_on_turn)\n',
        encoding="utf-8",
    )

    (target / "frontend.ts").write_text(
        f"// Frontend UIPluginBundle for {display} (auto-discovered by frontend/src/registry/extensions.ts).\n"
        f"import {{ lazy }} from 'react'\n"
        f"import type {{ UIPluginBundle }} from '../../frontend/src/registry/plugins'\n\n"
        f"const StatusPill = lazy(async () => ({{\n"
        f"  default: () => null,\n"
        f"}}))\n\n"
        f"const bundle: UIPluginBundle = {{\n"
        f"  id: 'ext.{slug}',\n"
        f"  name: '{display}',\n"
        f"  views: [\n"
        f"    {{\n"
        f"      statusBar: {{\n"
        f"        id: '{slug}-status',\n"
        f"        title: '{display}',\n"
        f"        order: 90,\n"
        f"        mount: StatusPill,\n"
        f"      }},\n"
        f"    }},\n"
        f"  ],\n"
        f"}}\n\n"
        f"export default bundle\n",
        encoding="utf-8",
    )

    (target / "test_plugin.py").write_text(
        f'"""Smoke test proving extensions/{slug} mounts into create_app() with zero kernel edits."""\n\n'
        f'from pathlib import Path\n'
        f'from fastapi.testclient import TestClient\n'
        f'from pivot_app.main import create_app\n'
        f'from pivot_app.settings import AppSettings\n\n\n'
        f'def test_{slug.replace("-", "_")}_mounts_without_kernel_edits(database: str, tmp_path: Path) -> None:\n'
        f'    ext_parent = Path(__file__).resolve().parents[1]\n'
        f'    cfg = AppSettings(\n'
        f'        database_url=database,\n'
        f'        admin_token="t",\n'
        f'        model_gateway_url="http://127.0.0.1:9",\n'
        f'        model_api_key="k",\n'
        f'        router_model="fake/model",\n'
        f'        root_dir=Path(__file__).resolve().parents[2],\n'
        f'        artifacts_dir=tmp_path / "blobs",\n'
        f'        use_fake_router=True,\n'
        f'        extension_dirs=(ext_parent,),\n'
        f'    )\n'
        f'    app = create_app(cfg)\n'
        f'    with TestClient(app) as client:\n'
        f'        resp = client.get("/api/v1/user/ext/{slug}/ping")\n'
        f'        assert resp.status_code == 200\n'
        f'        assert resp.json()["plugin"] == "{slug}"\n',
        encoding="utf-8",
    )
    return target


def list_plugins(base_dir: Path | None = None) -> dict[str, object]:
    ext_dir = base_dir or (ROOT / "extensions")
    res = discover_extension_dirs((ext_dir,))
    return {
        "builtin": [getattr(p, "name", "") for p in builtin_feature_plugins()],
        "extensions": [m.to_dict() for m in res.manifests],
        "diagnostics": list(res.diagnostics),
    }


def reload_plugin(ext_id: str, *, origin: str = "http://127.0.0.1:4174", sock_path: Path | None = None) -> dict[str, Any]:
    """Trigger live zero-restart hot-reload on a running local Pivot dev server."""
    base = origin.rstrip("/")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    sock = sock_path or (ROOT / ".artifacts" / "dev" / "login.sock")
    if sock.exists():
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(3.0)
            conn.connect(str(sock))
            ticket = conn.recv(4096).decode("utf-8").strip()
        login_req = urllib.request.Request(
            f"{base}/pivot2/api/dev/login",
            data=ticket.encode("utf-8"),
            headers={"Content-Type": "text/plain", "Origin": base},
            method="POST",
        )
        with opener.open(login_req, timeout=5) as resp:
            if resp.status not in (200, 204):
                raise RuntimeError(f"dev login failed: HTTP {resp.status}")
    reload_req = urllib.request.Request(
        f"{base}/pivot2/api/v1/user/host/extensions/{ext_id}/reload",
        data=b"{}",
        headers={"Content-Type": "application/json", "Origin": base},
        method="POST",
    )
    with opener.open(reload_req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pivot plugin", description="Manage drop-in Pivot2 extensions")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Scaffold a zero-kernel-edit full-stack plugin under extensions/")
    p_new.add_argument("slug", help="Lowercase plugin id, e.g. weekly-digest")
    p_new.add_argument("--title", default=None)
    p_new.add_argument("--dir", default=None)

    p_list = sub.add_parser("list", help="List built-in and drop-in extensions")
    p_list.add_argument("--dir", default=None)

    p_doc = sub.add_parser("doctor", help="Validate all drop-in extensions and report diagnostics")
    p_doc.add_argument("--dir", default=None)

    p_reload = sub.add_parser("reload", help="Hot-reload a drop-in extension on the running local dev server")
    p_reload.add_argument("ext_id", help="Extension id, e.g. runtime-pulse")
    p_reload.add_argument("--url", default="http://127.0.0.1:4174", help="Pivot server origin")

    args = parser.parse_args(argv)
    base = Path(args.dir).resolve() if getattr(args, "dir", None) else None
    if args.cmd == "new":
        created = scaffold_plugin(args.slug, title=args.title, base_dir=base)
        print(json.dumps({"created": str(created), "files": sorted(p.name for p in created.iterdir())}, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "list":
        print(json.dumps(list_plugins(base), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "doctor":
        info = list_plugins(base)
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 1 if info["diagnostics"] else 0
    if args.cmd == "reload":
        try:
            print(json.dumps(reload_plugin(args.ext_id, origin=args.url), indent=2, ensure_ascii=False))
            return 0
        except (OSError, RuntimeError, urllib.error.URLError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
