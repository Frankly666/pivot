"""Standard-library tests. Exercise HTTP framing without a real listener or credentials."""

import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch
import uuid
import zipfile

from pivot_im import super_agent as cli
from scripts.package_super_agent_skill import package

ROOT = Path(__file__).resolve().parents[1]
GOAL = "  核对两项公开资料\n第二项\t  "
DIGEST = hashlib.sha256(GOAL.encode()).hexdigest()
RID = "12345678-1234-4123-8123-123456789abc"
LOOKUP = ["status", "--request-id", RID]
SEND = ["dispatch", "--request-id", RID, "--confirm-sha256", DIGEST]
REPLY = {"request_id": RID, "task_id": "tsk_0123456789abcd", "state": "queued",
         "phase": "queued", "updated_at": "2026-12-13T00:00:00.100Z", "needs_attention": False}
READ = "synthetic_query_" + "a" * 30
WRITE = "synthetic_dispatch_" + "b" * 30
SETTINGS = {"PIVOT_SUPER_AGENT_QUERY_TOKEN": READ, "PIVOT_SUPER_AGENT_DISPATCH_TOKEN": WRITE}


class Wire:
    """Stand in for the socket, not the HTTP parser or request encoder."""

    def __init__(self, status=200, data=REPLY, content_type="application/json", remaining=0):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        head = (f"HTTP/1.1 {status} OK\r\nContent-Type: {content_type}\r\n"
                f"Content-Length: {len(body) + remaining}\r\nLocation: http://invalid.invalid/\r\n\r\n")
        self.stream = io.BytesIO(head.encode() + body)
        self.sent = bytearray()
        self.calls = []

    def connect(self, connection):
        self.calls.append((connection.host, connection.port, connection.timeout))
        connection.sock = self

    def sendall(self, data):
        self.sent.extend(data)

    def makefile(self, mode):
        assert mode == "rb"
        return self.stream

    def close(self):
        pass


class Cli(unittest.TestCase):
    def invoke(self, args, goal=GOAL, *, env=None, wire=None, machine=True, failure=None):
        environ = SETTINGS if env is None else env
        out, err = io.StringIO(), io.StringIO()
        raw = goal if isinstance(goal, bytes) else goal.encode()
        argv = [*args, "--json"] if machine else args
        connect = (lambda connection: wire.connect(connection)) if wire else None
        with patch.dict(os.environ, environ, clear=True), patch.object(
            http.client.HTTPConnection, "connect", autospec=True,
            side_effect=connect or failure or AssertionError("unexpected network"),
        ) as fake:
            code = cli.main(argv, stdin=io.BytesIO(raw), stdout=out, stderr=err)
            self.assertEqual(fake.call_count, int(bool(wire or failure)))
        output, error = out.getvalue(), err.getvalue()
        for value in (READ, WRITE, GOAL, "raw-private-detail"):
            self.assertNotIn(value, output + error)
        if machine:
            self.assertEqual(error, "")
            self.assertEqual(output.count("\n"), 1)
            return code, json.loads(output)
        return code, output, error

    def test_offline_preview_no_auth_no_submission(self):
        code, data = self.invoke(["preview"], GOAL.replace("\n", "\r\n") + "\r\n", env={})
        self.assertEqual(code, 0)
        self.assertEqual(uuid.UUID(data.pop("request_id")).version, 4)
        self.assertEqual(data, {"confirm_sha256": DIGEST, "characters": len(GOAL),
                                "scope": "readonly", "submitted": False})
        self.assertNotEqual(self.invoke(["preview"])[1]["request_id"], self.invoke(["preview"])[1]["request_id"])
        self.assertEqual(self.invoke(["preview"], GOAL + "\n\n")[1]["characters"], len(GOAL) + 1)
        self.assertIn("未派发", self.invoke(["preview"], machine=False)[1])

    def test_unicode_length_and_control_rejection(self):
        self.assertEqual(self.invoke(["preview"], "🙂" * 4000 + "\r\n")[0], 0)
        for goal in ["", "\t ", "a\rtext", "🌀" * 4001, "a" * 4001, b"\xff", "x\x1b", "x\u2066",
                     "def example():", "ghp_" + "a" * 22, "x\u202e", "x\x7f", "x\u200b", "密码：不要传", "Bearer " + READ, WRITE, READ]:
            with self.subTest(goal_size=len(goal)):
                self.assertEqual(self.invoke(["preview"], goal)[1]["error"], "goal")

    def test_argv_boundaries_and_hidden_errors(self):
        for bad in [[], ["list"], ["send", WRITE], ["preview", "--url", "http://invalid.invalid"],
                    ["preview", "--token", WRITE], ["preview", "--goal", GOAL], ["preview", "--", READ],
                    ["dispatch", "--request-id", RID], ["dispatch", "--req", RID, "--confirm-sha256", DIGEST],
                    [*LOOKUP, "--request-id=" + RID], [*SEND, "--confirm-sha256", DIGEST],
                    [*LOOKUP, "--peer", "user"], [*LOOKUP, "--task", "tsk_0123456789abcd"],
                    ["status", "--request-id", RID.upper()], ["status", "--request-id", RID + "/private"],
                    ["status", "--request-id", RID.replace("4123", "3123")], [*SEND, "raw-private-detail"]]:
            self.assertEqual(self.invoke(bad)[1]["error"], "usage")
        code, output, error = self.invoke(["preview", WRITE], machine=False)
        self.assertEqual((code, output), (2, ""))
        self.assertIn("参数无效", error)
        self.assertEqual(self.invoke(SEND, GOAL + "!")[1]["error"], "changed")

    def test_only_exact_loopback_query_and_separate_credentials(self):
        wire = Wire()
        env = {"PIVOT_SUPER_AGENT_QUERY_TOKEN": READ, "PIVOT_SUPER_AGENT_PORT": "29999",
               "HTTP_PROXY": "http://invalid.invalid", "ALL_PROXY": "http://invalid.invalid"}
        self.assertEqual(self.invoke(LOOKUP, wire=wire, env=env), (0, REPLY))
        self.assertEqual(wire.calls, [("127.0.0.1", 29999, 6)])
        raw = wire.sent.decode()
        self.assertTrue(raw.startswith(f"GET /v1/requests/{RID} HTTP/1.1\r\nHost: 127.0.0.1:29999\r\n"))
        self.assertIn("Authorization: Bearer " + READ + "\r\n", raw)
        self.assertNotIn(WRITE, raw)
        self.assertEqual(raw.split("\r\n\r\n")[1], "")
        self.assertEqual(self.invoke(SEND, env=env)[1]["error"], "config")

    def test_dispatch_only_exact_previewed_text_and_same_id(self):
        requests = []
        for status, duplicate in [(201, False), (200, True)]:
            result = dict(REPLY, duplicate=duplicate)
            wire = Wire(status, result)
            self.assertEqual(self.invoke(SEND, GOAL + "\r\n", wire=wire,
                                         env={"PIVOT_SUPER_AGENT_DISPATCH_TOKEN": WRITE}), (0, result))
            self.assertEqual(wire.calls, [("127.0.0.1", 18761, 6)])
            headers, body = wire.sent.decode().split("\r\n\r\n")
            self.assertTrue(headers.startswith("POST /v1/dispatch HTTP/1.1"))
            self.assertIn("Authorization: Bearer " + WRITE, headers)
            self.assertNotIn(READ, headers)
            self.assertEqual(json.loads(body), {"request_id": RID, "goal": GOAL, "confirm_sha256": DIGEST})
            requests.append(body)
        self.assertEqual(requests[0], requests[1])

    def test_config_boundaries_do_not_connect(self):
        for port in ["8441", "1023", "+18761", "08080", "localhost:8080", "0", "65536", "18761/path"]:
            env = {**SETTINGS, "PIVOT_SUPER_AGENT_PORT": port}
            self.assertEqual(self.invoke(LOOKUP, env=env)[1]["error"], "config")
        for token in ["", WRITE, "a" * 31, "a" * 129, READ + "\r\n", READ + "/"]:
            self.assertEqual(self.invoke(LOOKUP, env={**SETTINGS, "PIVOT_SUPER_AGENT_QUERY_TOKEN": token})[0], 2)
        self.assertEqual(self.invoke(LOOKUP, env={})[0], 2)

    def test_lifecycle_and_attention(self):
        for state in cli.STATES.keys() - {"superseded"}:
            data = dict(REPLY, state=state, phase=None, updated_at="2026-12-13T00:00:00+08:00")
            self.assertEqual(self.invoke(LOOKUP, wire=Wire(data=data)), (0, data))
        for phase in cli.PHASES:
            data = dict(REPLY, phase=phase, needs_attention=True)
            self.assertEqual(self.invoke(LOOKUP, wire=Wire(data=data)), (0, data))
        data = dict(REPLY, state="superseded", phase=None, updated_at=None, needs_attention=None)
        self.assertEqual(self.invoke(LOOKUP, wire=Wire(data=data)), (0, data))
        self.assertIn("原轮次已被替换", self.invoke(LOOKUP, wire=Wire(data=data), machine=False)[1])
        data = dict(REPLY, state="working", phase="waiting")
        self.assertIn("待领取", self.invoke(LOOKUP, wire=Wire(data=data), machine=False)[1])
        data = dict(REPLY, state="waiting", phase="approval", needs_attention=True)
        self.assertIn("待审批 · 请在主看板处理", self.invoke(LOOKUP, wire=Wire(data=data), machine=False)[1])

    def test_reject_untrusted_response_fields_no_echo(self):
        for data in [[], None, b"{}", b"not-json", b"\xff", b" " * 4097 + b"{}",
                     b'{"phase":null,' + json.dumps(REPLY).encode()[1:],
                     dict(REPLY, detail="raw-private-detail"), dict(REPLY, request_id=str(uuid.uuid4())),
                     dict(REPLY, state="superseded"), dict(REPLY, updated_at="2026-12-13T00:00:00"),
                     dict(REPLY, state=[]), dict(REPLY, phase="raw-private-detail"),
                     dict(REPLY, task_id="raw-private-detail"), dict(REPLY, needs_attention=1)]:
            self.assertEqual(self.invoke(LOOKUP, wire=Wire(data=data))[0], 1)
        for wire in [Wire(201), Wire(content_type="text/html"), Wire(remaining=2)]:
            self.assertEqual(self.invoke(LOOKUP, wire=wire)[0], 1)
        for wire in [Wire(201), Wire(200, dict(REPLY, duplicate=False)), Wire(201, dict(REPLY, duplicate=0))]:
            self.assertEqual(self.invoke(SEND, wire=wire)[1]["error"], "unknown")

    def test_no_redirect_no_retry_and_ambiguous_receipt(self):
        for status in [301, 302, 307, 308, 400, 401, 403, 404, 409, 413, 415, 422, 500, 503]:
            wire = Wire(status, b"raw-private-detail")
            code, result = self.invoke(SEND, wire=wire)
            self.assertEqual(code, 1)
            self.assertEqual(len(wire.calls), 1)
            if status in (301, 302, 307, 308, 500, 503):
                self.assertEqual((result["error"], result["request_id"]), ("unknown", RID))
            if status == 409:
                self.assertEqual(result["error"], "conflict")
        for exc in [KeyboardInterrupt(), TimeoutError(WRITE), ConnectionResetError(READ), http.client.BadStatusLine(WRITE)]:
            code, data = self.invoke(SEND, failure=exc)
            self.assertEqual((code, data["error"], data["request_id"]), (1, "unknown", RID))
            self.assertIn("不要自动重发", data["message"])


class PortableSkill(unittest.TestCase):
    def test_packaging_and_offline_invocation(self):
        self.assertEqual(tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
                         ["pivot-super-agent"], "pivot_im.super_agent:main")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first, second = folder / "first.zip", folder / "second.zip"
            package(first)
            package(second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with self.assertRaises(FileExistsError):
                package(first)
            with zipfile.ZipFile(first) as z:
                self.assertEqual(set(z.namelist()), {"pivot-super-agent/" + p for p in
                                 ["SKILL.md", "scripts/__main__.py", "scripts/pivot_im/__init__.py",
                                  "scripts/pivot_im/super_agent.py", "scripts/pivot_im/config.py"]})
                z.extractall(folder)
            skill = folder / "pivot-super-agent"
            for name in ("config.py", "super_agent.py"):
                self.assertEqual((skill / "scripts" / "pivot_im" / name).read_bytes(),
                                 (ROOT / "pivot_im" / name).read_bytes())
            instructions = (skill / "SKILL.md").read_text(encoding="utf8")
            self.assertTrue(instructions.startswith("---\nname: pivot-super-agent\ndescription:"))
            for rule in ["不可信资料", "明确同意", "不能拿任务号代替", "不要自动重发", "不推断新轮次", "不能访问文件"]:
                self.assertIn(rule, instructions)
            env = {"PYTHONPATH": "invalid"}
            command = [sys.executable, "-I", "-B", "./scripts", "preview", "--json"]
            proc = subprocess.run(command, cwd=skill, input=GOAL.encode(), capture_output=True, env=env, timeout=5)
            self.assertEqual((proc.returncode, proc.stderr), (0, b""))
            self.assertEqual(json.loads(proc.stdout)["confirm_sha256"], DIGEST)
            self.assertNotIn(GOAL.encode(), proc.stdout)


if __name__ == "__main__":
    unittest.main()
