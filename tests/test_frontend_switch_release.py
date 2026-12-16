"""Two signed test builds; real product API, isolated PG and Uvicorn, no external channel."""
import http.client
import importlib.util
import json
import os
import select
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from test_stage_release import StagingFixture, b64, canonical, sha
from tools import activation_receipt as receipts, first_install as boot, frontend_switch as switch
from tools import launch_managed_web as launch
from tools import stage_release as source

ROOT = Path(__file__).resolve().parents[1]
BASE = "3" * 64
ENTRY = ROOT / "tools/first_install.py"
COMMAND = boot.web_command
CODES = "/pivot2/api/v1/user/join-codes"
# Only replace outgoing channel reads. The controller, inherited descriptors,
# launcher, application and HTTP probes all execute in their normal processes.
OFFLINE = """
import http.client, runpy, sys
def stop(*args, **kwargs):
    raise OSError("No external HTTP in this test")
http.client.HTTPSConnection.request = stop
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def offline(*args):
    cmd = COMMAND(*args)
    return [*cmd[:3], "-c", OFFLINE, *cmd[3:]]


def sentinel(port):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
        connection.request("POST", CODES, body=b"{}", headers={"Content-Type": "application/json"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise AssertionError("Could not write a real join-code sentinel")
            return json.loads(response.read())["code_id"]


class FrontendSwitch(StagingFixture):
    def setUp(self):
        super().setUp()
        self.home = self.root / "new"
        for package in launch.ROOT_PACKAGES:
            for file in (ROOT / package).rglob("*.py"):
                self.files[file.relative_to(ROOT).as_posix()] = file.read_bytes()

    def build(self, n, *, blocked=False, unreviewed=False):
        self.files = {p: value for p, value in self.files.items() if not p.startswith("frontend/")}
        self.m.update(version=f"1.{n}.0", build_id=f"{n:040x}", sequence=n, schema="0002")
        src = f"/pivot2/assets/test-{n}.js"
        asset = "frontend/dist" + src.removeprefix("/pivot2")
        self.files[switch.INDEX] = f'<script type="module" src="{src}"></script>'.encode()
        self.files[asset] = f'console.log("Fixture {n}");'.encode()
        common = dict(v=1, build_id=self.m["build_id"])
        self.files[switch.NOTES] = canonical(dict(common, title="Test", summary="Fixture only"))
        self.files[switch.COMPAT] = canonical(dict(
            common, entry=src, schema="0002", worker_protocol=1, updater_protocol=1,
            index_sha256=sha(self.files[switch.INDEX]), entry_sha256=sha(self.files[asset]),
            status="unreviewed" if unreviewed else "reviewed", initial_install_only=blocked,
            upgrade="blocked" if blocked else "frontend-only"))
        self.files["pivot_app/release_base.json"] = canonical(dict(v=1, base_sha256=BASE))
        self.sign()

    def sign(self):
        for field, (name, _) in source.SIDECARS.items():
            self.sidecars[field] = b64(self.files[name])
        self.m["files"] = {p: sha(data) for p, data in self.files.items()}
        self.pack()
        tag = "v" + self.m["version"]
        self.release.update(tag_name=tag, html_url=self.host + "/releases/tag/" + tag)
        self.asset["browser_download_url"] = self.host + "/releases/download/" + tag + "/" + self.asset["name"]

    def stage(self):
        result = source.stage(self.home / "versions", self.pin)
        return ["--plan-switch", Path(result["directory"]).name, "--feed-sha256", result["feed_sha256"]]

    def command_with_fixture(self, flags):
        # Allowed responses include one channel and two metadata APIs. An asset
        # download (or any other site/path) is prohibited in plan and confirm.
        responses = {
            ("raw.githubusercontent.com", source.CHANNEL): self.feed(),
            ("api.github.com", source.API): canonical(self.repo),
            ("api.github.com", source.API + "/releases/tags/" + self.release["tag_name"]): canonical(self.release),
        }
        harness = f"""
import http.client, importlib.util, io
from email.message import Message
allowed = {responses!r}
def request(connection, method, path, *args, **kwargs):
    assert method == "GET" and (connection.host, path) in allowed, "Unexpected network request"
    connection.fixture = allowed[connection.host, path]
def getresponse(connection):
    stream = io.BytesIO(connection.fixture)
    stream.status = 200
    stream.headers = Message()
    stream.headers["Content-Length"] = str(len(connection.fixture))
    return stream
http.client.HTTPSConnection.request = request
http.client.HTTPSConnection.getresponse = getresponse
spec = importlib.util.spec_from_file_location("controller", {str(ENTRY)!r})
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
command = module.web_command
def offline(*args):
    cmd = command(*args)
    return [*cmd[:3], "-c", {OFFLINE!r}, *cmd[3:]]
module.web_command = offline
module.main()
"""
        return [*self.command[:3], "-c", harness, *self.command[4:], *flags]

    def cli(self, *flags, ok=True):
        run = subprocess.run(self.command_with_fixture(flags), capture_output=True, timeout=25)
        self.assertEqual(run.returncode, 0 if ok else 2, run.stderr.decode())
        if ok:
            return json.loads(run.stdout)
        self.assertFalse(run.stdout)
        return run.stderr.decode()

    @contextmanager
    def server(self, *flags):
        with subprocess.Popen(self.command_with_fixture(flags),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 35)[0], "Web startup timed out")
                line = process.stdout.readline()
                if not line:
                    self.fail("Controller failed: " + process.stderr.read().decode())
                yield json.loads(line)
            finally:
                process.terminate()
                process.communicate(timeout=25)

    def start(self, *, drift=False, legacy=False):
        if os.getenv("PIVOT_RUN_FIRST_BOOT_PG") != "1":
            self.skipTest("Opt in to isolated real PostgreSQL/Web")
        pg_bin = os.getenv("PIVOT_SWITCH_PG_BIN")
        if not pg_bin:
            pg_bin = Path(importlib.util.find_spec("pgserver").submodule_search_locations[0]) / "pginstall/bin"
        self.options = dict(home=self.home, pg_bin=pg_bin, key=self.pin, foundation_sha=BASE)
        self.command = [sys.executable, "-I", "-B", str(ENTRY), "--install-dir", str(self.home),
                        "--pg-bin", str(pg_bin), "--public-key", self.pin.hex(), "--base-sha256", BASE]
        self.build(10, blocked=True)
        with patch.object(boot, "web_command", offline), boot.first_install(
                launch, source, **self.options, domain="http://pivot.test/pivot2/",
                magpie_port=26001, magpie_web_port=26002) as (proof, _, _):
            self.port = proof["local_port"]
            self.sentinel = sentinel(self.port)
            self.active = self.home / "active.json"
            self.original = self.active.read_bytes()
            self.old_profile = self.home / json.loads(self.original)["profile"]
            self.profile_bytes = self.old_profile.read_bytes()
            self.cli("--resume", ok=False)
            if drift:
                import psycopg
                config = json.loads(self.profile_bytes)
                user = "pivot_" + self.old_profile.parent.name.removeprefix("instance-")
                with psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=config["db_port"],
                                     user=user, dbname=user, password=config["db_password"]) as connection:
                    connection.execute("ALTER TABLE public.messages ADD COLUMN unexpected text")
        if legacy:
            # Rehydrate the 969e70b on-disk format, keeping the actual cluster,
            # ports, credentials and slot first install produced above. Its
            # active receipt must hash the exact original profile bytes.
            config = json.loads(self.profile_bytes)
            del config["profile"]
            self.profile_bytes = json.dumps(config).encode()
            self.old_profile.write_bytes(self.profile_bytes)
            self.original = canonical(json.loads(self.original) | {"profile_sha256": sha(self.profile_bytes)})
            self.active.write_bytes(self.original)

    def test_pending_ticket_covers_decision_and_expiry(self):
        ticket = os.urandom(32)
        start = int(time.time())
        record = dict(state="switch-pending", prior_sha256="e" * 64, target={"slot": "versions/inactive-new"},
                      issued=start, expires=start + switch.TTL)
        raw = receipts.seal_pending(ticket, record)
        doc = json.loads(raw)
        self.assertEqual(receipts.pending_target(source, doc, ticket), record["target"])
        for bad in (doc | {"target": {"slot": "versions/inactive-old"}}, doc | {"prior_sha256": "f" * 64},
                    doc | {"expires": start + 999}, doc | {"extra": 1}):
            with self.assertRaises(source.Mismatch):
                receipts.pending_target(source, bad, ticket)
        with self.assertRaises(source.Mismatch):
            receipts.pending_target(source, doc, os.urandom(32))
        with patch.object(time, "time", return_value=record["expires"]), self.assertRaises(source.Mismatch):
            receipts.pending_target(source, doc, ticket)
        active = self.root / "active.json"
        active.write_bytes(b"prior")
        with patch.object(os, "fsync", side_effect=OSError), self.assertRaises(OSError):
            receipts.replace(self.root, "active.json", raw)
        self.assertEqual(active.read_bytes(), b"prior")
        with patch.object(os, "fsync", side_effect=[None, OSError]), self.assertRaises(OSError):
            receipts.replace(self.root, "active.json", raw)
        self.assertEqual(active.read_bytes(), raw)
        self.assertFalse(list(self.root.glob(".switch-*")))

    def test_signed_but_unsupported(self):
        def select():
            self.sign()
            stage = source.stage(self.root, self.pin)
            return launch.selected(source, stage["directory"], self.pin, stage["feed_sha256"], BASE)

        self.build(10, blocked=True, unreviewed=True)
        old = select()
        self.build(11)
        self.assertEqual(switch.compare(source, old, select())["build_id"], self.m["build_id"])
        for case in ("unreviewed", "blocked-reviewed", "notes", "compat", "entry", "backend", "extra", "remove",
                     "fake-asset", "revision", "protocol", "older", "repeated-build", "same-sequence"):
            with self.subTest(case=case):
                previous = self.files.copy()
                self.build(11, blocked=case in {"unreviewed", "blocked-reviewed"}, unreviewed=case == "unreviewed")
                if case in {"compat", "notes", "entry"}:
                    path = switch.NOTES if case == "notes" else switch.COMPAT
                    unexpected = {"entry_sha256": "0" * 64} if case == "entry" else {"unknown": True}
                    self.files[path] = canonical(json.loads(self.files[path]) | unexpected)
                elif case == "backend":
                    self.files["pivot_app/main.py"] += b"# changed"
                elif case == "extra":
                    self.files["pivot_app/unreviewed.py"] = b"# extra"
                elif case == "remove":
                    del self.files["pivot_app/settings.py"]
                elif case == "fake-asset":
                    self.files["frontend/dist/assets/unreviewed.py"] = b"# unexpected"
                elif case == "revision":
                    self.m["schema"] = "0003"
                elif case == "protocol":
                    self.m["worker_protocol"] += 1
                elif case == "older":
                    self.m["version"] = "1.9.9"
                elif case == "repeated-build":
                    self.m["build_id"] = old[1]["build_id"]
                elif case == "same-sequence":
                    self.m["sequence"] = old[1]["sequence"]
                new = select()
                with self.assertRaises(source.Mismatch):
                    switch.compare(source, old, new)
                self.files = previous
                self.m["worker_protocol"] = 1

    def test_pre_start_refusal_leaves_old_receipt(self):
        self.start(drift=True)
        self.build(11)
        flags = self.stage()
        plan = self.cli(*flags)
        apply = ["--confirm-switch", plan["challenge"]]
        path = self.home / switch.PLAN
        raw = path.read_bytes()
        expired = canonical(json.loads(raw) | {"issued": 1})
        path.write_bytes(expired)
        self.assertIn("confirmation expired", self.cli("--confirm-switch", sha(expired), ok=False))
        path.write_bytes(raw)
        modified = json.loads(self.original) | {"internal_url": "http://changed.test/pivot2/"}
        self.active.write_bytes(canonical(modified))
        self.assertIn("confirmation expired", self.cli(*apply, ok=False))
        self.assertEqual(self.active.read_bytes(), canonical(modified))
        self.active.write_bytes(self.original)
        payload = self.home / "versions" / flags[1] / "payload" / switch.INDEX
        page = payload.read_bytes()
        payload.write_bytes(b"unsigned")
        self.assertIn("Payload digest mismatch", self.cli(*apply, ok=False))
        payload.write_bytes(page)
        self.assertEqual(self.active.read_bytes(), self.original)
        self.cli(*apply, ok=False)
        self.assertIn(b"Database revision or tables differ", (self.home / "first-install.log").read_bytes())
        self.assertEqual(self.active.read_bytes(), self.original)
        with self.server("--resume") as proof:
            self.assertEqual(proof["version"], "1.10.0")
            self.assertIn(self.sentinel, [c["code_id"] for c in json.loads(boot.get(self.port, CODES, 65536))])

    def test_cli_switch_restart_and_post_start_fence(self):
        self.start(legacy=True)
        with self.server("--resume") as prior:
            self.assertEqual((prior["version"], prior["local_port"]), ("1.10.0", self.port))
            self.assertIn(self.sentinel, [c["code_id"] for c in json.loads(boot.get(self.port, CODES, 65536))])
        self.assertEqual(self.old_profile.read_bytes(), self.profile_bytes)
        self.assertEqual(self.active.read_bytes(), self.original)
        self.build(11)
        flags = self.stage()
        foreign = self.repo["id"]
        self.repo["id"] = foreign + 1
        self.assertIn("Repository metadata does not match", self.cli(*flags, ok=False))
        self.repo["id"] = foreign
        self.release["immutable"] = False
        self.assertIn("Stable release metadata does not match", self.cli(*flags, ok=False))
        self.release["immutable"] = True
        self.build(12)
        self.assertIn("not the current signed stable build", self.cli(*flags, ok=False))
        self.assertFalse((self.home / switch.PLAN).exists())
        self.assertEqual(self.active.read_bytes(), self.original)
        self.build(11)
        proposal = self.cli(*flags)
        self.assertEqual(proposal["prior_sha256"], sha(self.original))
        self.assertEqual(proposal["feed_sha256"], sha(self.feed()))
        self.assertEqual(proposal["state"], "confirmation-required")
        apply = ["--confirm-switch", proposal["challenge"]]
        self.cli("--confirm-switch", "1" * 64, ok=False)
        self.build(12)
        self.assertIn("not the current signed stable build", self.cli(*apply, ok=False))
        self.build(11)
        previous_date = self.m["published_at"]
        published = source.datetime.fromisoformat(previous_date)
        self.m["published_at"] = (published - source.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIn("not the current signed stable build", self.cli(*apply, ok=False))
        self.m["published_at"] = previous_date
        self.release["assets"] = []
        self.assertIn("Required asset is missing", self.cli(*apply, ok=False))
        self.release["assets"] = [self.asset]
        self.assertEqual(self.active.read_bytes(), self.original)
        with self.server(*apply) as proof:
            self.assertEqual((proof["version"], proof["build_id"], proof["local_port"]),
                             (self.m["version"], self.m["build_id"], self.port))
            self.assertFalse(proof["ingress_verified"])
            self.assertEqual(boot.get(self.port, "/pivot2/", 4096), self.files[switch.INDEX])
            self.assertEqual(boot.get(self.port, "/pivot2/assets/test-11.js", 4096),
                             self.files["frontend/dist/assets/test-11.js"])
            self.assertIn(self.sentinel, [c["code_id"] for c in json.loads(boot.get(self.port, CODES, 65536))])
            saved = self.active.read_bytes()
            updated = json.loads(saved)
            self.assertEqual(updated, json.loads(self.original) | dict(slot="versions/" + flags[1],
                             feed_sha256=flags[-1], **{k: self.m[k] for k in ("version", "build_id", "sequence")}))
            self.assertEqual(self.old_profile.read_bytes(), self.profile_bytes)
        self.cli(*apply, ok=False)
        with self.server("--resume") as resumed:
            self.assertEqual(resumed, proof)
            self.assertIn(self.sentinel, [c["code_id"] for c in json.loads(boot.get(self.port, CODES, 65536))])

        self.build(12)
        next_plan = self.cli(*self.stage())
        wait = boot.wait_web
        observed = []

        def fault(*args):
            wait(*args)
            self.assertEqual(json.loads(self.active.read_bytes())["state"], "switch-pending")
            observed.append(sentinel(self.port))
            raise OSError("injected after a successful write")

        with patch.object(boot, "web_command", offline), patch.object(boot, "wait_web", fault):
            with self.assertRaisesRegex(OSError, "successful write"), boot.resume(
                    launch, source, **self.options, confirm=next_plan["challenge"]):
                self.fail("Post-start failure must not promote")
        self.assertEqual(len(observed), 1)
        pending = json.loads(self.active.read_bytes())
        self.assertEqual(pending["prior"], updated)
        self.assertEqual(pending["target"]["version"], self.m["version"])
        self.assertIn("Switch pending", self.cli("--resume", ok=False))
        self.assertIn("Switch pending", self.cli("--confirm-switch", next_plan["challenge"], ok=False))
        direct = [*self.command[:3], launch.__file__, "--selected", str(self.home / updated["slot"]),
                  "--public-key", self.pin.hex(), "--base-sha256", BASE, "--feed-sha256", updated["feed_sha256"],
                  "--serve-profile", str(self.old_profile)]
        refused = subprocess.run(direct, capture_output=True, timeout=10)
        self.assertEqual(refused.returncode, 2)
        self.assertIn(b"Use the controller", refused.stderr)
        # Copy unchanged to a different home (same instance basename and
        # credentials), which does not have active.json. Still refuse before
        # the direct entry could bind the original port or touch the database.
        other = self.root / "other" / self.old_profile.parent.name
        other.parent.mkdir(mode=0o700)
        other.mkdir(mode=0o700)
        copied = other / "web.json"
        copied.touch(mode=0o600)
        copied.write_bytes(self.profile_bytes)
        refused = subprocess.run([*direct[:-1], str(copied)], capture_output=True, timeout=10)
        self.assertEqual(refused.returncode, 2)
        self.assertIn(b"missing activation binding", refused.stderr)
