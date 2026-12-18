"""Isolated acceptance controller for one proven, unpublished GitHub tag build.

This is not installed as a production systemd unit. It keeps the existing
managed profile and browser RPC, and swaps only the controller source for an
explicitly pinned local verification bundle.
"""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
from threading import Event, Thread


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from candidate_source import CandidateSource
from pivot_release_update.control import Journal, ReleaseController
from pivot_release_update.host import SystemdHost
from pivot_release_update.ipc import ControllerLease, ControlServer
from pivot_release_update.managed import NATIVE_SOURCE, approved_profile
from pivot_release_update.manifest import UpdateError
from pivot_release_update.supervisor import ReleaseSupervisor


MARKER = Path("/etc/pivot2-acceptance/isolated")
MARKER_DATA = b"pivot2-isolated-acceptance-v1\n"


def isolated():
    try:
        info = MARKER.lstat()
        parent = MARKER.parent.lstat()
    except OSError as exc:
        raise UpdateError("isolated acceptance marker is unavailable") from exc
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or info.st_nlink != 1 or info.st_size != len(MARKER_DATA)
            or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0
            or parent.st_mode & 0o022 or MARKER.read_bytes() != MARKER_DATA):
        raise UpdateError("isolated acceptance marker is not trusted")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--profile-sha256", required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tree", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    isolated()
    profile = approved_profile(args.profile, args.profile_sha256)
    if profile.source != NATIVE_SOURCE or profile.gh is None or profile.trusted_root is None:
        raise UpdateError("candidate acceptance needs an already-approved native profile")
    host = SystemdHost(profile)
    if not Path("/run/systemd/system").is_dir():
        raise UpdateError("candidate acceptance needs a real systemd host")
    now = lambda: datetime.now(timezone.utc)
    source = CandidateSource(profile, args.candidate, tag=args.tag, commit=args.commit,
                             tree=args.tree, now=now)
    lease = ControllerLease(profile.ctl, uid=profile.controller_uid, sharing_gid=profile.sharing_gid)
    lease.prepare_endpoint()
    platform = ("linux", "amd64")
    supervisor = ReleaseSupervisor(
        profile.release_root, install_id=profile.installation, public_key=None,
        host_os=platform[0], arch=platform[1], source=source, adapter=host, now=now,
        sharing_gid=profile.sharing_gid,
    )
    controller = ReleaseController(
        supervisor=supervisor, source=source, key=None, platform=platform,
        ready=host.ready, inventory=host.inventory, validate_slot=host.validate_slot,
        validate_boot=host.validate_boot,
        journal=Journal(profile.release_root / "controller" / "progress.json"), now=now,
    )
    controller.recover()
    stop = Event()
    with ControlServer(profile.ctl, client_uid=profile.app_uid, controller=controller,
                       sharing_gid=profile.sharing_gid) as endpoint:
        lease.record_listener(endpoint)
        poll = Thread(target=controller.poll, args=(stop,), name="pivot-candidate-discover", daemon=True)
        poll.start()

        def shutdown(_signal, _stack):
            stop.set()
            Thread(target=endpoint.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        try:
            endpoint.serve_forever()
        finally:
            stop.set()


if __name__ == "__main__":
    try:
        main()
    except (UpdateError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"Candidate acceptance controller refused ({type(exc).__name__}).", file=sys.stderr)
        raise SystemExit(2)
