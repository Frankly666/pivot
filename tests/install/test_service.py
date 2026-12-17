"""Isolated service-contract tests. The small UDS HTTP responder is NOT a deployed Pivot."""
from contextlib import contextmanager
import importlib.util
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pivot_private_service", ROOT / "deploy/cloud_service.py")
service = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(service)
CFG = {"mode": "cloud", "version": "1.0.0", "origin": "https://pivot.example.test", "port": 18771}
INSTANCE = "1234567890abcdef" * 2


@contextmanager
def fixture(path, *, contract="pivot2-cloud-v1", version="1.0.0", instance=INSTANCE,
            ok=True, status=200, redirect="/login", page=b"Pivot password", leak=False):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers["host"]))
            if self.path == "/api/health":
                payload = json.dumps(dict(ok=ok, contract=contract, version=version, instance=instance)).encode()
                code = status
            elif self.path == "/pivot2/":
                code, payload = (200 if leak else 303), b""
            elif self.path == "/login":
                code, payload = 200, page
            else:
                code, payload = 404, b""
            self.send_response(code)
            self.send_header("Content-Length", str(len(payload)))
            if code == 303:
                self.send_header("Location", redirect)
            self.end_headers()
            self.wfile.write(payload)

    with socketserver.UnixStreamServer(str(path), Handler) as server:
        path.chmod(0o660)
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            yield seen
        finally:
            server.shutdown()
            thread.join(timeout=3)


def unix_supported():
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
            return True
    except PermissionError:
        return False


needs_unix = unittest.skipUnless(unix_supported(), "AF_UNIX creation denied: real UDS acceptance blocked")


class ServiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.sock = self.root / "probe.sock"

    @needs_unix
    def test_dedicated_socket_owner_no_trespass(self):
        with service.owner_socket(self.sock) as sock:
            self.assertTrue(stat.S_ISSOCK(self.sock.stat().st_mode))
            self.assertEqual(stat.S_IMODE(self.sock.stat().st_mode), 0o660)
            self.assertEqual(sock.getsockname(), str(self.sock))
        self.assertFalse(self.sock.exists())

    @needs_unix
    def test_existing_socket_or_file_not_unlinked(self):
        self.sock.write_text("other")
        with self.assertRaisesRegex(OSError, "Address already in use"), service.owner_socket(self.sock):
            self.fail("overwrote existing file")
        self.assertEqual(self.sock.read_text(), "other")

    def test_public_directory_rejected(self):
        self.root.chmod(0o755)
        with self.assertRaises(service.local.Blocked), service.owner_socket(self.sock):
            self.fail("accepted public directory")

    @needs_unix
    def test_real_uds_probe_and_origin(self):
        with fixture(self.sock) as seen:
            service.probe(CFG, INSTANCE, self.sock)
        self.assertEqual(seen, [(p, "pivot.example.test") for p in ("/api/health", "/pivot2/", "/login")])

    @needs_unix
    def test_no_success_on_wrong_instance_failure_open_redirect_or_spurious_200(self):
        cases = [{"status": 502}, {"contract": "pivot2"}, {"version": "1.0.1"}, {"ok": False},
                 {"instance": "0" * 32}, {"leak": True}, {"redirect": "https://unrelated.example/"},
                 {"page": b"Welcome to nginx!"}]
        for idx, case in enumerate(cases):
            sock = self.root / f"{idx}.sock"
            with self.subTest(case=case), fixture(sock, **case), self.assertRaises(service.local.Blocked):
                service.probe(CFG, INSTANCE, sock)

    @needs_unix
    def test_refuses_public_socket(self):
        with fixture(self.sock) as seen:
            self.sock.chmod(0o666)
            with self.assertRaises(service.local.Blocked):
                service.probe(CFG, INSTANCE, self.sock)
            self.assertEqual(seen, [])

    def test_no_ready_when_no_upstream(self):
        with patch.object(service, "probe", side_effect=ConnectionRefusedError), self.assertRaisesRegex(
                service.local.Blocked, "未|没有"):
            service.await_ready(CFG, INSTANCE, timeout=0)

    def test_in_memory_cloud_readiness_contract(self):
        health = {"ok": True, "contract": "pivot2-cloud-v1", "version": "1.0.0", "instance": INSTANCE}
        for key, wrong in (("version", "2.0.0"), ("contract", "pivot2"), ("instance", "0" * 32), ("ok", False)):
            with self.subTest(key=key), patch.object(service, "response") as get:
                get.return_value = (200, None, json.dumps(dict(health, **{key: wrong})).encode())
                with self.assertRaises(service.local.Blocked):
                    service.probe(CFG, INSTANCE, self.sock)
        for redirect in ((200, None, b"data"), (303, "https://fake.example.org", b"")):
            with self.subTest(redirect=redirect), patch.object(service, "response") as get:
                get.side_effect = [(200, None, json.dumps(health).encode()), redirect]
                with self.assertRaises(service.local.Blocked):
                    service.probe(CFG, INSTANCE, self.sock)
        with patch.object(service, "response") as get:
            get.side_effect = [(200, None, json.dumps(health).encode()), (303, "/login", b""),
                               (200, None, b"Pivot password")]
            service.probe(CFG, INSTANCE, self.sock)
            self.assertEqual(get.call_args_list[0].args[0].host, "pivot.example.test")
            get.side_effect = [(502, None, b"failure")]
            with self.assertRaises(service.local.Blocked):
                service.probe(CFG, INSTANCE, self.sock)

    def test_refuse_permission_error_without_tcp_fallback(self):
        with patch.object(service.socket, "socket", side_effect=PermissionError) as sock, \
                self.assertRaises(PermissionError), service.owner_socket(self.sock):
            self.fail("unexpected TCP fallback")
        sock.assert_called_once_with(socket.AF_UNIX, socket.SOCK_STREAM)

    def test_local_only_port(self):
        with patch.object(service, "UnixConnection") as uds, patch.object(service, "response") as get:
            get.side_effect = [(200, None, b'{"ok":true,"contract":"pivot2","plugins":5}'),
                               (307, "/login", b""), (200, None, b"Pivot password")]
            service.probe(dict(CFG, mode="local", origin=None), INSTANCE)
            uds.assert_not_called()
            self.assertEqual(get.call_args_list[0].args[0].host, "127.0.0.1")

    def test_unit_protection_and_liveness(self):
        unit = service.service_unit(self.root, 1000, 1000, "f" * 64)
        for requirement in ("User=1000", "Group=1000", "ProtectSystem=strict", "NoNewPrivileges=true",
                            "UMask=0077", "RuntimeDirectoryMode=0750", "KillMode=mixed",
                            "WantedBy=multi-user.target", "ExecStartPost=", "bootstrap.py --service", "f" * 64 + " ready"):
            self.assertIn(requirement, unit)
        self.assertIn("/opt/pivot-python-3.12.16/python/bin/python3.12", unit)
        self.assertNotIn("sudo", unit)
        self.assertNotIn(CFG["origin"], unit)

    @unittest.skipUnless(Path("/usr/bin/systemd-analyze").exists()
                         and Path("/opt/pivot-python-3.12.16/python/bin/python3.12").is_file(),
                         "no offline systemd verifier or pinned Python")
    def test_systemd_offline_parse_only(self):
        (self.root / "runtime/bin").mkdir(parents=True)
        (self.root / "runtime/bin/python").symlink_to(sys.executable)
        (self.root / "app").mkdir()
        (self.root / "state").mkdir()
        unit = self.root / "pivot2-v1.service"
        unit.write_text(service.service_unit(self.root, os.getuid(), os.getgid(), "b" * 64))
        checked = subprocess.run(["/usr/bin/systemd-analyze", "verify", "--man=no", "--generators=no", unit],
                                 timeout=20, text=True, capture_output=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_first_boot_owner_credentials_are_derived_and_not_reset(self):
        password = secrets.token_urlsafe(20)
        ports = service.local.Ports(18771)
        state = self.root / "state"
        with patch.object(service, "BASE", self.root), patch.object(service, "STATE", state), \
                patch.object(service.local, "STATE", state), \
                patch.object(service.sys.stdin, "isatty", return_value=True), \
                patch.object(service.local.getpass, "getpass", return_value=password) as prompt:
            service.provision(ports, 'f' * 64)
            cfg = service.local.configure(ports)
            self.assertEqual(prompt.call_count, 2)
            self.assertEqual(len(cfg["salt"]), 32)
            self.assertEqual(len(cfg["hash"]), 64)
            self.assertEqual(cfg["hash"], service.local.derive(password, bytes.fromhex(cfg["salt"])))
            instance = service.local.secret(state / "instance")
            self.assertRegex(instance, r"^[0-9a-f]{32}$")
            self.assertEqual((state / "first-start").read_text().strip(), "pending")
            self.assertNotIn(password, (state / "settings.json").read_text())
            self.assertNotIn(password, (self.root / "pivot2-v1.service").read_text())
            with self.assertRaises(service.local.Blocked):
                service.provision(ports, 'f' * 64)
            self.assertEqual(service.local.secret(state / "instance"), instance)
            self.assertEqual(prompt.call_count, 2)

    def test_provision_without_terminal_never_opens_web(self):
        state = self.root / "state"
        with patch.object(service, "STATE", state), patch.object(service.sys.stdin, "isatty", return_value=False), \
                self.assertRaises(service.local.Blocked):
            service.provision(service.local.Ports(18771), 'f' * 64)
        self.assertFalse(state.exists())

    def test_no_new_database_or_password_on_missing_state(self):
        state = self.root / "state"
        state.mkdir(mode=0o700)
        with patch.object(service, "STATE", state), \
                patch.object(service.local, "configure") as init, \
                patch.object(service.local, "start_pg") as pg, \
                self.assertRaises(service.local.Blocked):
            service.start(CFG, service.local.Ports(18771), INSTANCE)
        init.assert_not_called()
        pg.assert_not_called()


if __name__ == "__main__":
    unittest.main()
