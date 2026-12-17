"""Opt-in disposable loopback PostgreSQL test. No existing data or external DB may be selected."""
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "deploy"), str(ROOT)]
import cloud_service as service

local = service.local
PG_BIN = os.environ.get("PIVOT_INSTALL_TEST_PG_BIN")


@unittest.skipUnless(PG_BIN, "requires explicit disposable PG16 test binaries")
class PrivateDatabaseTest(unittest.TestCase):
    def test_private_cluster_identity_migration_restart_and_missing_cluster_fail_closed(self):
        import psycopg

        folder = Path(PG_BIN)
        self.assertTrue(folder.is_absolute() and os.getuid() > 0)
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(ROOT)
        with tempfile.TemporaryDirectory() as tmp, patch.object(local, "STATE", Path(tmp)):
            state = Path(tmp)
            for sub in ("logs", "home"):
                (state / sub).mkdir(mode=0o700)
            for name in ("postgres", "gateway", "owner", "console"):
                local.private_write(state / (name + ".key"), secrets.token_hex(32))
            env = local.child_env(state / "home")
            with socket.socket(socket.AF_INET) as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            ports = local.Ports(port - 1)
            marker = secrets.token_hex(16)
            for boot in range(2):
                with ExitStack() as run:
                    database, process = local.start_pg(run, ports, folder, env)
                    self.assertTrue(local.owned(process.pid, [port]))
                    with psycopg.connect(database.replace("postgresql+psycopg://", "postgresql://")) as db:
                        self.assertIsNotNone(db.execute("SELECT version_num FROM alembic_version").fetchone())
                        self.assertEqual(db.execute("SHOW data_directory").fetchone()[0], str(state / "postgres"))
                        if not boot:
                            db.execute("CREATE TABLE pivot_install_probe(v text)")
                            db.execute("INSERT INTO pivot_install_probe VALUES (%s)", (marker,))
                        else:
                            self.assertEqual(db.execute("SELECT v FROM pivot_install_probe").fetchone()[0], marker)
                self.assertIsNotNone(process.poll())
            before = (state / "cluster-id").read_text()
            (state / "postgres").rename(state / "preserved")
            with ExitStack() as run, self.assertRaises(local.Blocked):
                local.start_pg(run, ports, folder, env)
            self.assertEqual((state / "cluster-id").read_text(), before)
            self.assertFalse((state / "postgres").exists())


if __name__ == "__main__":
    unittest.main()
