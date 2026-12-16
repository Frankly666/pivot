"""Offline first-boot rehearsal. Fixtures never sign for the real repository."""

import contextlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from test_stage_release import StagingFixture, b64, canonical, sha
from tools import launch_managed_web as launch
from tools import stage_release

REPO = Path(__file__).resolve().parents[1]
BASE = "b" * 64
LAUNCH = REPO / "tools/launch_managed_web.py"
NETWORK_OFF = """
import socket
def blocked(*args, **kwargs):
    raise AssertionError("verification cannot connect")
socket.create_connection = blocked
"""


class FirstBoot(StagingFixture):
    def setUp(self):
        super().setUp()
        for package in launch.ROOT_PACKAGES:
            for file in (REPO / package).rglob("*.py"):
                self.files[file.relative_to(REPO).as_posix()] = file.read_bytes()
        self.files["frontend/dist/index.html"] = b'<!doctype html><script src="/pivot2/assets/fixture.js"></script>'
        self.files["frontend/dist/assets/fixture.js"] = b'console.log("fixture, not Pivot production frontend");'
        self.files["pivot_app/release_base.json"] = canonical({"base_sha256": BASE, "v": 1})
        self.sidecars["foundation_b64"] = b64(self.files["pivot_app/release_base.json"])
        self.m["files"] = {file: sha(data) for file, data in self.files.items()}
        self.pack()
        self.staged = stage_release.stage(self.root, self.pin)
        self.active = Path(self.staged["directory"])
        self.payload = self.active / "payload"
        self.options = ["--selected", str(self.active), "--public-key", self.pin.hex(),
                        "--feed-sha256", self.staged["feed_sha256"], "--base-sha256", BASE]

    def command(self, code=NETWORK_OFF, options=None):
        head = ("import sys,runpy;"
                f"sys.path.extend({[str(Path(s).resolve()) for s in sys.path if s.endswith('site-packages')]!r});"
                f"sys.argv[0]={str(LAUNCH)!r};\n")
        tail = f'runpy.run_path({str(LAUNCH)!r}, run_name="__main__")'
        return [sys.executable, "-I", "-B", "-c", head + code + "\n" + tail, *(options or self.options)]

    def verify_cli(self, *, options=None, ok=True):
        before = sorted(str(p) for p in self.active.rglob("*"))
        ran = subprocess.run(self.command(options=options), cwd=self.active, capture_output=True, text=True, timeout=10)
        self.assertEqual(ran.returncode, 0 if ok else 2, ran.stderr)
        self.assertEqual(sorted(str(p) for p in self.active.rglob("*")), before)
        if ok:
            self.assertEqual(json.loads(ran.stdout)["state"], "verified")
        else:
            self.assertFalse(ran.stdout)
        return ran

    def test_offline_verify_entry_does_not_import_app_or_fetch(self):
        self.verify_cli()
        invalid_python = b"this is not a Python entry point\n"
        self.files["pivot_app/main.py"] = invalid_python
        self.m["files"]["pivot_app/main.py"] = sha(invalid_python)
        self.pack()
        self.staged = stage_release.stage(self.root, self.pin)
        self.active = Path(self.staged["directory"])
        self.options[1] = str(self.active)
        self.options[5] = self.staged["feed_sha256"]
        self.verify_cli()

    def test_wrong_key_receipt_or_foundation(self):
        for idx in (3, 5, 7):
            options = self.options.copy()
            options[idx] = "d" * 64
            self.verify_cli(options=options, ok=False)

    def test_wrong_payload_and_unsigned_files(self):
        entry = self.payload / "pivot_app/main.py"
        before = entry.read_bytes()
        entry.write_bytes(b"changed")
        self.verify_cli(ok=False)
        entry.write_bytes(before)
        extra = self.payload / "pivot_app/unsigned.py"
        extra.write_bytes(b"# not allowed")
        self.verify_cli(ok=False)
        extra.unlink()
        self.verify_cli()

    def test_no_links_or_unfinished_slot(self):
        entry = self.payload / "pivot_app/main.py"
        backup = self.root / "copy.py"
        backup.write_bytes(entry.read_bytes())
        entry.unlink()
        entry.symlink_to(backup)
        self.verify_cli(ok=False)
        entry.unlink()
        entry.write_bytes(backup.read_bytes())
        partial = self.root / ".staging-fixture"
        self.active.rename(partial)
        self.active = partial
        self.verify_cli(options=[self.options[0], str(partial), *self.options[2:]], ok=False)

    def test_profile_has_no_fallback(self):
        state = self.root / ("instance-" + "a" * 24)
        state.mkdir(mode=0o700)
        profile = state / "web.json"
        config = {"profile": str(profile), "http_port": 27001, "db_port": 27002, "magpie_port": 27003,
                  "magpie_web_port": 27004,
                  "db_password": "a" * 48, "admin_token": "b" * 48}
        profile.write_bytes(canonical(config))
        profile.chmod(0o600)
        with patch.dict(os.environ, {"PIVOT_PORT": "8441", "PIVOT_DATABASE_URL": "postgresql://unrelated"}):
            _, settings = launch.provision(stage_release, profile, self.payload)
        self.assertEqual(settings["port"], 27001)
        self.assertEqual(settings["host"], "127.0.0.1")
        self.assertTrue(settings["database_url"].endswith("/pivot_" + "a" * 24))
        for bad in (config | {"http_port": 8441}, config | {"db_port": 27001},
                    config | {"magpie_port": 3425}, config | {"database": "old"},
                    config | {"profile": str(profile.with_name("copy.json"))}):
            profile.write_bytes(canonical(bad))
            with self.assertRaises(stage_release.Mismatch):
                launch.provision(stage_release, profile, self.payload)
        elsewhere = self.root / "different-home" / state.name
        elsewhere.parent.mkdir(mode=0o700)
        elsewhere.mkdir(mode=0o700)
        copy = elsewhere / profile.name
        copy.touch(mode=0o600)
        copy.write_bytes(canonical(config))
        with self.assertRaisesRegex(stage_release.Mismatch, "profile path differs"):
            launch.provision(stage_release, copy, self.payload)
        del config["profile"]
        legacy = canonical(config)
        profile.write_bytes(legacy)
        with self.assertRaisesRegex(stage_release.Mismatch, "missing activation binding"):
            launch.provision(stage_release, profile, self.payload)
        for wrong in ((copy, sha(legacy)), (profile, "0" * 64)):
            with self.assertRaisesRegex(stage_release.Mismatch, "profile changed"):
                launch.provision(stage_release, profile, self.payload, activated_profile=wrong)

    def test_occupied_port_refuses_before_app_import(self):
        state = self.root / ("instance-" + "e" * 24)
        state.mkdir(mode=0o700)
        profile = state / "web.json"
        profile.touch(mode=0o600)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            profile.write_bytes(canonical(
                {"profile": str(profile), "db_port": 27002, "http_port": port,
                 "magpie_port": 27003, "magpie_web_port": 27004,
                 "db_password": "a" * 48, "admin_token": "b" * 48}))
            code = NETWORK_OFF + """
import builtins
original = builtins.__import__
def gate(name, *args, **kwargs):
    if name.split(".")[0] == "pivot_app":
        raise AssertionError("Must reserve the port before importing app")
    return original(name, *args, **kwargs)
builtins.__import__ = gate
"""
            ran = subprocess.run(self.command(code, [*self.options, "--serve-profile", str(profile)]),
                                 cwd=self.root, capture_output=True, text=True, timeout=6)
        self.assertEqual(ran.returncode, 2, ran.stderr)
        self.assertIn("Could not validate or start", ran.stderr)

    def test_first_web_boot_with_isolated_postgres(self):
        if os.getenv("PIVOT_RUN_FIRST_BOOT_PG") != "1":
            self.skipTest("Opt in to the subprocess rehearsal with isolated PostgreSQL")
        pg_spec = importlib.util.find_spec("pgserver")
        self.assertIsNotNone(pg_spec, "The test dependency pgserver provides PostgreSQL")
        pg_bin = Path(pg_spec.submodule_search_locations[0]) / "pginstall/bin"
        import psycopg
        from alembic import command
        from alembic.config import Config

        def reserve_ports():
            with contextlib.ExitStack() as stack:
                sockets = [stack.enter_context(socket.socket()) for _ in range(4)]
                for s in sockets:
                    s.bind(("127.0.0.1", 0))
                return [s.getsockname()[1] for s in sockets]

        web, db, model, magpie_web = reserve_ports()
        state = self.root / ("instance-" + "d" * 24)
        state.mkdir(mode=0o700)
        profile = state / "web.json"
        db_pw = "a" * 48
        profile.write_bytes(canonical(
            {"profile": str(profile), "db_port": db, "http_port": web, "magpie_port": model, "magpie_web_port": magpie_web,
             "db_password": db_pw, "admin_token": "b" * 48}))
        profile.chmod(0o600)
        pg_dir = self.root / "qa-db"
        admin_password = self.root / "test-only-admin-password"
        admin_password.write_text(("c" * 48) + "\n")
        admin_password.chmod(0o600)
        subprocess.run([str(pg_bin / "initdb"), "-D", str(pg_dir), "-U", "fixture_admin",
                        "--auth-host=scram-sha-256", "--auth-local=trust", "--pwfile", str(admin_password),
                        "--no-locale", "--encoding=UTF8"], capture_output=True, check=True, timeout=20)
        # TCP loopback-only. No shared system or Unix socket is used.
        pg = subprocess.Popen([str(pg_bin / "postgres"), "-D", str(pg_dir), "-h", "127.0.0.1",
                               "-p", str(db), "-c", "unix_socket_directories="],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.monotonic() + 10
            user = "pivot_" + "d" * 24
            while True:
                try:
                    connection = psycopg.connect(host="127.0.0.1", port=db, user="fixture_admin",
                                                 password="c" * 48, dbname="postgres", autocommit=True)
                    break
                except psycopg.OperationalError:
                    if pg.poll() is not None or time.monotonic() >= end:
                        raise
                    time.sleep(0.05)
            with connection:
                connection.execute(f"CREATE ROLE {user} LOGIN PASSWORD '{db_pw}'")
                connection.execute(f"CREATE DATABASE {user} OWNER {user}")
            cfg = Config(str(REPO / "alembic.ini"))
            cfg.set_main_option("script_location", str(REPO / "migrations"))
            cfg.set_main_option("sqlalchemy.url", f"postgresql+psycopg://{user}:{db_pw}@127.0.0.1:{db}/{user}")
            command.upgrade(cfg, "head")
            code = f"""
import contextlib, http.client, io
from email.message import Message
feed = {(self.active / "feed.json").read_bytes()!r}
def response(connection):
    assert connection.host == "raw.githubusercontent.com"
    body = io.BytesIO(feed)
    body.status = 200
    body.headers = Message()
    body.headers["Content-Length"] = str(len(feed))
    return body
http.client.HTTPSConnection.request = lambda *args, **kwargs: None
http.client.HTTPSConnection.getresponse = response
"""
            server = subprocess.Popen(self.command(code, [*self.options, "--serve-profile", str(profile)]),
                                      cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                end = time.monotonic() + 10

                def get(route):
                    with urllib.request.urlopen(f"http://127.0.0.1:{web}{route}", timeout=1) as handle:
                        return handle.read()
                while True:
                    try:
                        self.assertTrue(json.loads(get("/pivot2/api/health"))["ok"])
                        break
                    except (TimeoutError, urllib.error.URLError):
                        if server.poll() is not None:
                            self.fail("Selected service failed to start: " + server.stdout.read()[-3000:])
                        if time.monotonic() >= end:
                            self.fail("Timed out starting the isolated selected service")
                        time.sleep(0.05)
                self.assertEqual(get("/pivot2/"), self.files["frontend/dist/index.html"])
                self.assertEqual(get("/pivot2/assets/fixture.js"), self.files["frontend/dist/assets/fixture.js"])
                out = json.loads(get("/pivot2/api/v1/user/release-status"))
                self.assertEqual(out, {"state": "current", "version": self.m["version"]})
            finally:
                server.terminate()
                server.communicate(timeout=10)
        finally:
            pg.terminate()
            pg.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
