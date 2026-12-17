"""Use the package's own PostgreSQL topology: SCRAM, private TCP, no shared socket/cluster."""
from pathlib import Path
from types import SimpleNamespace
import os
import secrets
import signal
import socket
import subprocess
import time

import pgserver
import psycopg
import pytest


@pytest.fixture(scope="session")
def pg_server(tmp_path_factory):
    directory = tmp_path_factory.mktemp("cloud-pg")
    directory.chmod(0o700)
    data = directory / "db"
    auth = directory / "auth"
    password = secrets.token_hex(24)
    auth.write_text(password + "\n")
    auth.chmod(0o600)
    pg = Path(pgserver.__file__).resolve().parent / "pginstall/bin"
    env = {"PATH": os.defpath, "LANG": "C", "HOME": str(directory)}
    subprocess.run([pg / "initdb", "-D", data, "-U", "pivot", "--encoding=UTF8", "--no-locale",
                    "--auth=scram-sha-256", f"--pwfile={auth}"], env=env, check=True,
                   stdout=subprocess.DEVNULL)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([pg / "postgres", "-D", data, "-h", "127.0.0.1", "-p", str(port),
                                "-c", "unix_socket_directories="], env=env, stdin=subprocess.DEVNULL)

    def get_uri(database="postgres"):
        return f"postgresql://pivot:{password}@127.0.0.1:{port}/{database}?connect_timeout=2"

    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("isolated PostgreSQL terminated")
            try:
                with psycopg.connect(get_uri()) as conn:
                    assert Path(conn.execute("SHOW data_directory").fetchone()[0]) == data
                break
            except psycopg.OperationalError:
                time.sleep(.1)
        else:
            raise RuntimeError("isolated PostgreSQL did not start")
        yield SimpleNamespace(get_uri=get_uri)
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            process.wait(timeout=15)
