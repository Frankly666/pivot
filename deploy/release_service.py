"""Optional trusted service process; never spawned by a Web request."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import signal
import sys
from threading import Event, Thread

# The administrator-pinned base cannot be replaced by a release archive.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pivot_release_update.control import Journal, ReleaseController
from pivot_release_update.host import SystemdHost
from pivot_release_update.ipc import ControllerLease, ControlServer
from pivot_release_update.managed import approved_profile, release_source
from pivot_release_update.manifest import UpdateError
from pivot_release_update.supervisor import ReleaseSupervisor


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--profile-sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    profile = approved_profile(args.profile, args.profile_sha256)
    host = SystemdHost(profile)
    if not Path("/run/systemd/system").is_dir():
        raise UpdateError("managed Web updating needs the approved Linux service manager")
    now = lambda: datetime.now(timezone.utc)
    source = release_source(profile, now=now)
    lease = ControllerLease(profile.ctl, uid=profile.controller_uid, sharing_gid=profile.sharing_gid)
    lease.prepare_endpoint()
    # Existing v1 server release artifacts use linux/amd64; the app's first-install
    # private-rc protocol is deliberately not accepted here.
    platform = ("linux", "amd64")
    supervisor = ReleaseSupervisor(profile.release_root, install_id=profile.installation,
                                   public_key=profile.raw_key, host_os=platform[0], arch=platform[1],
                                   source=source, adapter=host, now=now, sharing_gid=profile.sharing_gid)
    controller = ReleaseController(supervisor=supervisor, source=source, key=profile.raw_key,
                                   platform=platform, ready=host.ready, inventory=host.inventory,
                                   validate_slot=host.validate_slot, validate_boot=host.validate_boot,
                                   journal=Journal(profile.release_root / "controller" / "progress.json"), now=now)
    controller.recover()
    stop = Event()
    with ControlServer(profile.ctl, client_uid=profile.app_uid, controller=controller,
                       sharing_gid=profile.sharing_gid) as endpoint:
        lease.record_listener(endpoint)
        poll = Thread(target=controller.poll, args=(stop,), name="pivot-release-discover", daemon=True)
        poll.start()
        def shutdown(_sig, _stack):
            stop.set()
            Thread(target=endpoint.shutdown, daemon=True).start()
        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        try:
            endpoint.serve_forever()
        finally:
            stop.set()


if __name__ == "__main__":
    main()
