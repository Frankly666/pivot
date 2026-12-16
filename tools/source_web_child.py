"""Serve one source checkout as the Pivot Web app on a loopback port.

The supervisor owns the public port and proxies here. This process does not
discover releases and does not switch versions.
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.root.resolve()
    sys.path.insert(0, str(root))
    os.chdir(root)

    import uvicorn
    from fastapi.responses import FileResponse, Response
    from pivot_app import AppSettings, create_app

    dist = root / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("frontend build missing")

    cfg = AppSettings.from_env(root_dir=root)
    app = create_app(cfg)

    @app.middleware("http")
    async def prefix(request, call_next):
        path = request.scope["path"]
        if path.startswith("/pivot2/api/"):
            request.scope["path"] = path[len("/pivot2"):]
        return await call_next(request)

    @app.get("/pivot2/{asset:path}", include_in_schema=False)
    def web(asset: str):
        key = asset or "index.html"
        target = (dist / key).resolve()
        if not str(target).startswith(str(dist.resolve())) or not target.is_file():
            return Response(status_code=404)
        return FileResponse(target, headers={"Cache-Control": "no-cache"})

    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
