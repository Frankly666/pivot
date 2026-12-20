"""Exercise the standalone installer's signed offline checks on non-Linux hosts.

Native Linux runs the unmodified CLI. Elsewhere emulate only the target OS
and its OpenSSL path in an isolated test process, never the signature result.
"""

import importlib.util
import platform
import shutil
import socket
import sys
from pathlib import Path
from unittest.mock import patch

BOOT = Path(__file__).resolve().parents[2] / "install/pivot.py"


NATIVE = sys.platform == "linux" and platform.machine() == "x86_64"


def command():
    entry = BOOT if NATIVE else __file__
    return [sys.executable, "-I", "-B", str(entry)]


if __name__ == "__main__":
    if "--check" not in sys.argv:
        raise SystemExit("This fixture supports offline verification only")
    spec = importlib.util.spec_from_file_location("offline_bootstrap", BOOT)
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    system_tool = installer.system_tool
    with patch.object(socket, "create_connection", side_effect=AssertionError("unexpected network request")), \
            patch.object(installer.sys, "platform", "linux"), \
            patch.object(installer.platform, "machine", return_value="x86_64"), \
            patch.object(installer, "system_tool",
                         lambda name: shutil.which(name) if name == "openssl" else system_tool(name)):
        raise SystemExit(installer.main())
