"""Keep one public Web URL while a confirmed source release replaces the child.

Discovery reads the original GitHub repository's latest immutable release and
locks its annotated tag to the full commit SHA. The page is not switched until
the user confirms. A target that fails to start leaves the old child serving.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

REPO = "Frankly666/pivot-agent-console"
SHA = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")

BANNER = """<script>
(function () {
  if (window.__pivotUpdateBanner) return;
  window.__pivotUpdateBanner = true;
  function draw(status) {
    if (!status || status.state !== "available" || document.getElementById("pivot-update-banner")) return;
    var box = document.createElement("div");
    box.id = "pivot-update-banner";
    box.setAttribute("role", "status");
    box.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:9999;max-width:360px;background:#fff;color:#111;border:1px solid #ddd;border-radius:12px;padding:12px 14px;box-shadow:0 8px 24px rgba(0,0,0,.12);font:14px/1.5 sans-serif";
    var title = document.createElement("div");
    title.textContent = "发现新版本 " + (status.tag || status.version || "");
    var notes = document.createElement("div");
    notes.textContent = status.notes || "";
    notes.style.margin = "6px 0 10px";
    var button = document.createElement("button");
    button.type = "button";
    button.textContent = "确认更新";
    button.onclick = function () {
      button.disabled = true;
      fetch("/pivot2/api/v1/user/release-confirm", {method: "POST"}).then(function (r) { return r.json(); }).then(function (result) {
        if (result.state === "updated") location.reload();
        else { button.disabled = false; notes.textContent = result.detail || "更新没有完成，当前版本继续运行"; }
      }).catch(function () { button.disabled = false; });
    };
    box.appendChild(title);
    box.appendChild(notes);
    box.appendChild(button);
    document.body.appendChild(box);
  }
  function poll() {
    fetch("/pivot2/api/v1/user/release-status", {cache: "no-store"}).then(function (r) { return r.json(); }).then(draw).catch(function () {});
  }
  poll();
  setInterval(poll, 2000);
})();
</script>
"""


def version_tuple(tag: str) -> tuple[int, ...]:
    if not TAG.fullmatch(tag):
        raise ValueError("invalid tag")
    return tuple(int(part) for part in tag[1:].split("."))


class Supervisor:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.lock = threading.Lock()
        self.installed_tag = args.installed_tag
        self.installed_commit = args.installed_commit
        self.backend_port = args.child_port
        self.child: subprocess.Popen | None = None
        self.state = "checking"
        self.candidate = None
        self.detail = ""
        self.next_port = args.child_port

    def github(self, path: str) -> dict:
        host = os.environ.get("PIVOT_RELEASE_API_HOST", "api.github.com")
        scheme = os.environ.get("PIVOT_RELEASE_API_SCHEME", "https")
        port = int(os.environ.get("PIVOT_RELEASE_API_PORT", "443" if scheme == "https" else "80"))
        conn_cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(host, port, timeout=8)
        try:
            conn.request("GET", path, headers={
                "User-Agent": "Pivot-source-discovery",
                "Accept": "application/vnd.github+json",
                "Accept-Encoding": "identity",
            })
            response = conn.getresponse()
            raw = response.read(512 * 1024)
            if response.status != 200:
                raise RuntimeError(f"github status {response.status}")
            doc = json.loads(raw)
            if not isinstance(doc, dict):
                raise RuntimeError("expected object")
            return doc
        finally:
            conn.close()

    def latest(self) -> dict:
        repo = self.github(f"/repos/{REPO}")
        if repo.get("full_name") != REPO or repo.get("private") is not False:
            raise RuntimeError("repository identity differs")
        release = self.github(f"/repos/{REPO}/releases/latest")
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not TAG.fullmatch(tag):
            raise RuntimeError("invalid stable tag")
        if release.get("draft") is not False or release.get("prerelease") is not False:
            raise RuntimeError("not a published stable release")
        if release.get("immutable") is not True:
            raise RuntimeError("release is not immutable")
        ref = self.github(f"/repos/{REPO}/git/ref/tags/{tag}")
        if ref.get("ref") != f"refs/tags/{tag}":
            raise RuntimeError("different tag ref")
        obj = ref.get("object") or {}
        if obj.get("type") == "tag":
            annotated = self.github(f"/repos/{REPO}/git/tags/{obj.get('sha')}")
            commit = (annotated.get("object") or {}).get("sha")
            if (annotated.get("object") or {}).get("type") != "commit":
                raise RuntimeError("annotated tag does not point at a commit")
        elif obj.get("type") == "commit":
            commit = obj.get("sha")
        else:
            raise RuntimeError("unexpected tag object")
        if not isinstance(commit, str) or not SHA.fullmatch(commit):
            raise RuntimeError("tag is not locked to a commit")
        notes = release.get("body") or release.get("name") or tag
        return {"tag": tag, "commit": commit, "notes": str(notes), "version": tag[1:]}

    def poll_loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                target = self.latest()
                with self.lock:
                    if target["tag"] == self.installed_tag and target["commit"] == self.installed_commit:
                        self.state = "current"
                        self.candidate = None
                    elif version_tuple(target["tag"]) > version_tuple(self.installed_tag):
                        self.state = "available"
                        self.candidate = target
                    else:
                        self.state = "unavailable"
                        self.candidate = None
                    self.detail = ""
            except Exception as exc:
                with self.lock:
                    self.state = "unavailable"
                    self.candidate = None
                    self.detail = str(exc)
            stop.wait(self.args.interval)

    def snapshot(self) -> dict:
        with self.lock:
            body = {
                "state": self.state,
                "installed_tag": self.installed_tag,
                "installed_commit": self.installed_commit,
            }
            if self.candidate:
                body.update({
                    "tag": self.candidate["tag"],
                    "version": self.candidate["version"],
                    "commit": self.candidate["commit"],
                    "notes": self.candidate["notes"],
                })
            if self.detail and self.state == "unavailable":
                body["detail"] = self.detail
            return body

    def git(self, repo: Path, *args: str) -> str:
        return subprocess.check_output(
            ["git", "-C", str(repo), *args], text=True, stderr=subprocess.STDOUT, timeout=60
        ).strip()

    def prepare(self, target: dict) -> Path:
        source = Path(self.args.source_repo).resolve()
        slot = Path(self.args.work_dir).resolve() / ("slot-" + target["commit"][:12])
        if slot.exists():
            shutil.rmtree(slot)
        slot.parent.mkdir(parents=True, exist_ok=True)
        subprocess.check_call(["git", "clone", "--no-checkout", str(source), str(slot)], stdout=subprocess.DEVNULL)
        self.git(slot, "fetch", "--tags", "origin")
        locked = self.git(slot, "rev-parse", f"refs/tags/{target['tag']}^{{commit}}")
        if locked != target["commit"]:
            raise RuntimeError("local tag does not match locked commit")
        self.git(slot, "checkout", "--detach", target["commit"])
        head = self.git(slot, "rev-parse", "HEAD")
        if head != target["commit"]:
            raise RuntimeError("checked out commit differs")
        dist = slot / "frontend" / "dist" / "index.html"
        if not dist.is_file():
            modules = Path(self.args.node_modules)
            if modules.is_dir() and not (slot / "frontend" / "node_modules").exists():
                shutil.copytree(modules, slot / "frontend" / "node_modules", symlinks=True)
            subprocess.check_call(
                ["npm", "run", "build", "--ignore-scripts"],
                cwd=slot / "frontend",
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
        if not dist.is_file():
            raise RuntimeError("target frontend build missing")
        return slot

    def start_child(self, root: Path, port: int) -> subprocess.Popen:
        env = os.environ.copy()
        env["PIVOT_DATABASE_URL"] = self.args.database_url
        env["PIVOT_ROUTER_MODE"] = "simulated"
        log = open(Path(self.args.work_dir) / f"child-{port}.log", "ab")
        proc = subprocess.Popen(
            [self.args.python, str(Path(__file__).with_name("source_web_child.py")),
             "--port", str(port), "--root", str(root)],
            cwd=str(root),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 25
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("target exited before ready")
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                conn.request("GET", "/pivot2/api/health")
                response = conn.getresponse()
                body = response.read()
                conn.close()
                if response.status == 200 and b'"ok":true' in body.replace(b" ", b""):
                    return proc
            except OSError:
                pass
            time.sleep(0.3)
        proc.terminate()
        raise RuntimeError("target did not become healthy")

    def confirm(self) -> dict:
        with self.lock:
            candidate = dict(self.candidate) if self.state == "available" and self.candidate else None
        if not candidate:
            return {"state": "rejected", "detail": "没有待确认的新版本"}
        try:
            fresh = self.latest()
            if fresh["tag"] != candidate["tag"] or fresh["commit"] != candidate["commit"]:
                raise RuntimeError("确认前目标版本已经变化")
            slot = self.prepare(fresh)
            self.next_port += 1
            port = self.next_port
            new_child = self.start_child(slot, port)
        except Exception as exc:
            return {"state": "kept", "detail": str(exc), "installed_tag": self.installed_tag,
                    "installed_commit": self.installed_commit}
        old = self.child
        with self.lock:
            self.child = new_child
            self.backend_port = port
            self.installed_tag = fresh["tag"]
            self.installed_commit = fresh["commit"]
            self.state = "current"
            self.candidate = None
        if old and old.poll() is None:
            old.terminate()
            try:
                old.wait(timeout=8)
            except subprocess.TimeoutExpired:
                old.kill()
        return {"state": "updated", "tag": fresh["tag"], "commit": fresh["commit"]}


def make_handler(supervisor: Supervisor):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            self.proxy()

        def do_POST(self):
            self.proxy()

        def do_HEAD(self):
            self.proxy()

        def proxy(self):
            path = urlsplit(self.path).path
            if path == "/pivot2/api/v1/user/release-status" and self.command == "GET":
                self.reply(200, supervisor.snapshot())
                return
            if path == "/pivot2/api/v1/user/release-confirm" and self.command == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                result = supervisor.confirm()
                self.reply(200, result)
                return
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            with supervisor.lock:
                port = supervisor.backend_port
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            headers = {k: v for k, v in self.headers.items() if k.lower() not in {"host", "content-length"}}
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                response = conn.getresponse()
                payload = response.read()
            except OSError:
                self.reply(502, {"state": "backend-unavailable"})
                return
            finally:
                conn.close()
            content_type = response.getheader("Content-Type") or ""
            if "text/html" in content_type and b"</body>" in payload:
                payload = payload.replace(b"</body>", BANNER.encode() + b"</body>", 1)
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() in {"transfer-encoding", "content-length", "connection"}:
                    continue
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def reply(self, status: int, payload: dict):
            raw = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--child-port", type=int, required=True)
    parser.add_argument("--installed-root", type=Path, required=True)
    parser.add_argument("--installed-tag", required=True)
    parser.add_argument("--installed-commit", required=True)
    parser.add_argument("--source-repo", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--python", required=True)
    parser.add_argument("--node-modules", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=5)
    args = parser.parse_args()
    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    supervisor = Supervisor(args)
    supervisor.child = supervisor.start_child(args.installed_root.resolve(), args.child_port)
    stop = threading.Event()
    threading.Thread(target=supervisor.poll_loop, args=(stop,), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(supervisor))
    print(json.dumps({"state": "listening", "port": args.port}), flush=True)
    try:
        server.serve_forever()
    finally:
        stop.set()
        if supervisor.child and supervisor.child.poll() is None:
            supervisor.child.terminate()


if __name__ == "__main__":
    main()
