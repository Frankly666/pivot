"""Opt-in real local service rehearsal. No provider, external account, public ingress or model call."""
from contextlib import contextmanager
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pivot_service_empty", ROOT / "deploy/cloud_service.py")
service = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(service)
PG_BIN = os.environ.get("PIVOT_INSTALL_TEST_PG_BIN")
MAGPIE = os.environ.get("PIVOT_INSTALL_TEST_MAGPIE")


def free_range():
    for _ in range(50):
        port = 30000 + secrets.randbelow(24000)
        try:
            for p in range(port, port + 4):
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.bind(("127.0.0.1", p))
        except OSError:
            continue
        return port
    raise AssertionError("no free loopback ports")


@contextmanager
def boot(base, config):
    exe = base / "app/deploy/cloud_service.py"
    cmd = [sys.executable, "-I", "-B", exe]
    env = {"HOME": str(base), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    with subprocess.Popen([*cmd, "start"], cwd=base, stdin=subprocess.DEVNULL, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as child:
        try:
            timeout = time.monotonic() + 80
            while True:
                if child.poll() is not None:
                    error = child.stderr.read().decode(errors="replace")
                    # Do not print process logs, DSNs, tokens or third-party details.
                    raise AssertionError("early exit: " + (
                        error.partition("Pivot 未就绪：")[2].split("。")[0][:80]
                        if error.startswith("Pivot 未就绪：") else "diagnostic withheld"))
                try:
                    service.probe(config, "")
                    break
                except (OSError, http.client.HTTPException):
                    if time.monotonic() > timeout:
                        raise AssertionError("local service did not become ready")
                    time.sleep(.25)
            ready = subprocess.run([*cmd, "ready"], env=env, cwd=base, capture_output=True, timeout=5)
            if ready.returncode:
                raise AssertionError("independent ready process failed")
            yield
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=60)


@unittest.skipUnless(PG_BIN and MAGPIE, "requires isolated PG16 + exact official Magpie binary")
class EmptyProvider(unittest.TestCase):
    def test_local_empty_provider_authenticated_boot_and_restart(self):
        lock = json.loads((ROOT / "deploy/magpie-release.lock").read_bytes())
        with Path(MAGPIE).open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream, "sha256").hexdigest(),
                             lock["assets"]["linux-x86_64"]["sha256"])
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = base / "app"
            for folder in ("migrations", "plugins", "skills", "pivot_app", "pivot_ledger", "pivot_ai",
                           "pivot_loop", "pivot_release_update", "pivot_worker", "pivot_im", "pivot_tools"):
                shutil.copytree(ROOT / folder, app / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (app / "deploy").mkdir()
            for script in ("preview.py", "preview_web.py", "cloud_service.py", "magpie-release.lock"):
                shutil.copyfile(ROOT / "deploy" / script, app / "deploy" / script)
            shutil.copyfile(ROOT / "alembic.ini", app / "alembic.ini")
            # Static sentinel, intentionally NOT a real UI acceptance.
            (app / "frontend/dist").mkdir(parents=True)
            (app / "frontend/dist/index.html").write_text("LOCAL_UI_FIXTURE")
            (app / "bin").mkdir()
            shutil.copyfile(MAGPIE, app / "bin/magpie")
            (app / "bin/magpie").chmod(0o700)
            cfg = {"mode": "local", "version": "1.0.0", "pg_bin": PG_BIN, "port": free_range(), "origin": None}
            (base / "installation.json").write_text(json.dumps(cfg))
            state = base / "state"
            state.mkdir(mode=0o700)
            password = secrets.token_urlsafe(32)
            salt = secrets.token_bytes(16)
            data = {"port": cfg["port"], "salt": salt.hex(), "hash": service.local.derive(password, salt)}
            service.local.private_write(state / "settings.json", json.dumps(data))
            service.local.private_write(state / "first-start", "pending")
            service.local.private_write(state / "instance", secrets.token_hex(16))
            for item in ("postgres", "gateway", "console", "owner"):
                service.local.private_write(state / (item + ".key"), secrets.token_urlsafe(32))
            for _ in range(2):
                with boot(base, cfg):
                    self.assertTrue((state / "gateway-installed").is_file())
                    self.assertFalse((state / "first-start").exists())
                    web = http.client.HTTPConnection("127.0.0.1", cfg["port"], timeout=5)
                    try:
                        web.request("POST", "/login", urlencode({"password": password}),
                                    {"Content-Type": "application/x-www-form-urlencoded",
                                     "Origin": f"http://127.0.0.1:{cfg['port']}"})
                        with web.getresponse() as login:
                            self.assertEqual(login.status, 303)
                            cookie = login.getheader("Set-Cookie").split(";", 1)[0]
                            login.read()
                        web.request("GET", "/pivot2/", headers={"Cookie": cookie})
                        with web.getresponse() as page:
                            self.assertEqual(page.status, 200)
                            self.assertEqual(page.read(), b"LOCAL_UI_FIXTURE")
                    finally:
                        web.close()
                    api = http.client.HTTPConnection("127.0.0.1", cfg["port"] + 2, timeout=5)
                    try:
                        auth = "Bearer " + service.local.secret(state / "gateway.key")
                        api.request("GET", "/v1/models", headers={"Authorization": auth})
                        with api.getresponse() as models:
                            self.assertEqual(models.status, 200)
                            model_list = json.loads(models.read())["data"]
                            self.assertTrue(isinstance(model_list, list))
                            self.assertEqual(len(model_list), 0)
                            print("Gateway reachable without account bootstrap, listed models:", len(model_list))
                    finally:
                        api.close()


if __name__ == "__main__":
    unittest.main()
