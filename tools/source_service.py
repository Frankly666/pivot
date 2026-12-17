"""Local-only first boot of an already prepared, independently pinned source checkout."""

import argparse
import asyncio
import hashlib
import importlib
import json
import os
import re
import stat
import subprocess
import sys
import types
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -B for the trusted source service")
    __package__ = "_pivot_source_service"
    package = sys.modules[__package__] = types.ModuleType(__package__)
    package.__path__ = [str(ROOT / "tools")]

from . import activation_receipt, first_install, launch_managed_web as launch
from . import stage_release as source
from .stage_release import require

MIME = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
        ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checkout(root, tag, commit):
    """Check a pinned detached, complete deployment checkout; never fetch or change it."""
    require(tag.startswith("v") and re.fullmatch("[0-9a-f]{40}", commit), "Invalid source pin")
    source.version(tag[1:])

    def git(*args):
        env = dict(first_install.SAFE_ENV, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
        return subprocess.check_output(["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                                       env=env, timeout=20, stderr=subprocess.DEVNULL).decode().strip()

    ref = "refs/tags/" + tag
    require(git("rev-parse", "--show-toplevel") == str(root)
            and git("remote", "get-url", "origin") in ("https://github.com/" + source.REPO,
                                                        "https://github.com/" + source.REPO + ".git")
            and git("rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
            and git("cat-file", "-t", ref) == "tag"
            and git("rev-parse", ref + "^{commit}") == commit == git("rev-parse", "HEAD")
            and not git("status", "--porcelain=v1", "--untracked-files=all")
            and all(line.startswith("H ") for line in git("ls-files", "-v").splitlines()),
            "Source identity or checkout differs from the approved revision")


def assets(root, expected):
    """Keep only the exact approved Vite responses in memory, never serve the source tree."""
    dist = root / "frontend/dist"
    require(dist.resolve(strict=True) == dist and dist.is_dir(), "Invalid Web directory")
    content, hashes = {}, {}
    remaining = 64 * 1024 * 1024
    for path in dist.rglob("*"):
        info = path.lstat()
        require(info.st_uid == os.getuid() and not info.st_mode & 0o022, "Untrusted build ownership")
        if stat.S_ISDIR(info.st_mode):
            continue
        relative = path.relative_to(dist).as_posix()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= remaining
                and (relative == "index.html" or re.fullmatch(
                    r"assets/[A-Za-z0-9_][A-Za-z0-9_.-]{0,155}\.(js|css|woff2|svg|png)", relative)),
                "Unexpected Web build entry")
        raw = path.read_bytes()
        remaining -= len(raw)
        require(remaining >= 0, "Web build too large")
        content[relative] = raw
        hashes["frontend/dist/" + relative] = digest(raw)
    require("index.html" in content and digest(activation_receipt.encode(hashes)) == expected,
            "Web build table does not match its independent pin")
    entry, _ = first_install.web_entry(content["index.html"], hashes)
    return content, entry


def verify_db(settings, pg_bin, data, system_id, *, resumed=False):
    """Require a dedicated, idle DB. Only a verified active record permits nonempty data."""
    import psycopg

    require(re.fullmatch("[0-9]{10,20}", system_id)
            and first_install.cluster_id(pg_bin, data, source) == system_id, "Wrong cluster")
    db = urlsplit(settings["database_url"])
    pid = (data / "postmaster.pid").read_text().splitlines()
    require(len(pid) >= 8 and pid[1] == str(data) and pid[3] == str(db.port)
            and pid[5] == "127.0.0.1" and pid[7].strip() == "ready", "Wrong PostgreSQL listener")
    with psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=db.port, user=db.username,
                         dbname=db.username, password=db.password, connect_timeout=3) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        row = conn.execute("SELECT current_database(), current_user, inet_server_port(), "
                           "pg_get_userbyid(datdba), (SELECT count(*) FROM pg_stat_activity "
                           "WHERE datname=current_database() AND pid<>pg_backend_pid()) "
                           "FROM pg_database WHERE datname=current_database()").fetchone()
        require(row == (db.username, db.username, db.port, db.username, 0), "Not an idle dedicated DB")
        require(conn.execute("SELECT version_num FROM public.alembic_version").fetchall() == [("0002",)],
                "Unprepared database schema")
        if resumed:
            return
        for name in ("tasks", "jobs", "messages", "events", "workers", "gates", "sessions", "settings", "idempotency"):
            require(not conn.execute("SELECT 1 FROM public." + name + " LIMIT 1").fetchone(),
                    "Refusing to run first boot on an existing instance")


def web_app(app, content):
    """Preserve the original API prefix, without exposing any filesystem path."""
    from fastapi import Response

    @app.middleware("http")
    async def prefix(request, call_next):
        path = request.scope["path"]
        if path.startswith("/pivot2/api/"):
            request.scope["path"] = path[len("/pivot2"):]
        return await call_next(request)

    @app.get("/pivot2/{asset:path}", include_in_schema=False)
    def web(asset: str):
        key = asset or "index.html"
        if key not in content:
            return Response(status_code=404)
        return Response(content[key], media_type=MIME[Path(key).suffix],
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    return app


def check_local(port, content, entry):
    health = json.loads(first_install.get(port, "/pivot2/api/health", 1024))
    require(health.get("ok") is True and health.get("contract") == "pivot2", "API not ready")
    for path, key in (("/pivot2/", "index.html"), (entry, entry[len("/pivot2/"):])):
        require(first_install.get(port, path, len(content[key])) == content[key], "Web response differs")


def run_app(app, listener, content, entry, tag, commit):
    import uvicorn

    port = listener.getsockname()[1]

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.should_exit or not self.started:
                return
            await asyncio.to_thread(check_local, port, content, entry)
            print(json.dumps({"state": "local-ready", "port": port, "tag": tag, "commit": commit,
                              "ingress_verified": False}), flush=True)

    server = Server(uvicorn.Config(app, host="127.0.0.1", port=port, workers=1,
                                   access_log=False, proxy_headers=False, log_config=None))
    server.run(sockets=[listener])
    require(server.started, "Service did not start")


def serve(args):
    # Bind discovery before any child is forked. Production keeps the stable
    # default; only an explicit test instance selects the prerelease listing.
    from . import source_release_monitor as discovery
    discovery.bind_source_channel(args.source_channel)
    require(os.geteuid() != 0 and sys.platform == "linux" and os.uname().machine == "x86_64",
            "Use the dedicated non-root Linux x86_64 owner")
    require(not any(k.startswith("PG") for k in os.environ), "Use a clean database environment")
    checkout(ROOT, args.tag, args.commit)
    content, entry = assets(ROOT, args.assets_sha256)
    profile = args.profile.absolute()
    home = profile.parent.parent
    require(not home.is_relative_to(ROOT) and not ROOT.is_relative_to(home)
            and not os.path.lexists(home / "active.json") and not os.path.lexists(home / "switch-pending.json"),
            "Separate new source instance required")
    with activation_receipt.lease(home, source):
        raw = launch.read_private(profile, 4096, source)
        require(digest(raw) == args.profile_sha256, "Provisioned profile differs")
        require(json.loads(raw).get("profile") == str(profile), "Expected an explicit profile binding")
        _, settings = launch.provision(source, profile, ROOT, activated_profile=(profile, args.profile_sha256))
        with launch.web_listener(settings["port"], None) as listener:
            origin, key_file = args.update_origin, args.update_key_file
            require(bool(origin) == bool(key_file), "Supply both source update options")
            if origin:
                from .source_update_runtime import active_pin, supervise
                key = launch.read_private(key_file.absolute(), 256, source).decode("ascii").removesuffix("\n")
                require(re.fullmatch("[A-Za-z0-9_-]{32,128}", key) and key != settings["admin_token"],
                        "Expected a separate private ingress key")
                initial = dict(root=str(ROOT), tag=args.tag, commit=args.commit, assets_sha256=args.assets_sha256)
                binding = dict(profile=str(profile), profile_sha256=args.profile_sha256, origin=origin,
                               database_id=args.pg_system_id, port=settings["port"], initial=initial,
                               source_channel=discovery.source_channel())
                active = active_pin(home, binding, initial)
                verify_db(settings, args.pg_bin, home / "postgres", args.pg_system_id,
                          resumed=active is not None)
                return supervise(listener=listener, home=home, settings=settings, origin=origin,
                                 owner_key=key, initial=active or initial, binding=binding)
            require(not os.path.lexists(home / "source-active.json"), "Resume via the managed source launcher")
            verify_db(settings, args.pg_bin, home / "postgres", args.pg_system_id)
            sys.path.insert(0, str(ROOT))
            app = importlib.import_module("pivot_app.main")
            require(Path(app.__file__).resolve() == ROOT / "pivot_app/main.py", "Wrong application entry")
            monitor = None
            if (ROOT / "tools/source_release_monitor.py").is_file():
                module = importlib.import_module(".source_release_monitor", __package__)
                monitor = module.SourceReleaseMonitor(checkout=ROOT, installed_tag=args.tag,
                                                      installed_commit=args.commit)
            service = app.create_app(app.AppSettings(**settings), release_monitor=monitor)
            run_app(web_app(service, content), listener, content, entry, args.tag, args.commit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tag", "commit", "assets-sha256", "profile-sha256", "pg-system-id"):
        parser.add_argument("--" + name, required=True)
    for name in ("profile", "pg-bin"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--update-origin")
    parser.add_argument("--update-key-file", type=Path)
    from . import source_release_monitor as discovery
    parser.add_argument("--source-channel", choices=(discovery.STABLE, discovery.TEST),
                        default=discovery.STABLE,
                        help="stable: /releases/latest (default); test: same-repo prereleases only")
    try:
        serve(parser.parse_args())
    except source.Mismatch as error:
        parser.exit(2, str(error) + "\n")
    except Exception:
        parser.exit(2, "Could not start the dedicated source service; no readiness claim\n")


if __name__ == "__main__":
    main()
