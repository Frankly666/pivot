"""Signed app identity and restart-reproducible plugin references."""
from dataclasses import asdict
import hashlib
import os
from pathlib import Path
import re
import stat
import sys

from sqlalchemy import text

from .manifest import UpdateError

MAX_ARCHIVE_BYTES = 12 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_MEMBERS = 300


def _restart_pin(plugins, name, expected, remaining):
    """Use the real restart input, never an archive held only in the old process."""
    from pivot_app.plugin.loader import _pack_plugin_dir, validate_plugin_dir

    plugin = plugins.get(name)
    current = plugins.get_archive(name, expected)
    if (plugin is None or plugin.sha256 != expected or not current
            or hashlib.sha256(current).hexdigest() != expected):
        raise UpdateError("retained plugin revision is not reproducible from the configured directory")
    root = plugin.root_dir
    if (not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir()
            or not os.statvfs(root).f_flag & os.ST_RDONLY):
        raise UpdateError("retained plugin directory is not on the protected read-only layer")
    size = 0
    for members, path in enumerate(root.rglob("*"), 1):
        info = path.lstat()
        if (members > MAX_MEMBERS or not (stat.S_ISDIR(info.st_mode)
                or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise UpdateError("retained plugin files are not safe or bounded")
        if stat.S_ISREG(info.st_mode):
            size += info.st_size
            if size > min(remaining, MAX_ARCHIVE_BYTES):
                raise UpdateError("retained plugin files exceed continuity check budget")
    parsed, errors, _ = validate_plugin_dir(root)
    if not parsed or errors or parsed.name != name or _pack_plugin_dir(root)[1] != expected:
        raise UpdateError("retained plugin bytes no longer match the runtime archive")
    return size


def inventory(ledger, plugins):
    """Read only the names, digests and minimal metadata needed to prove restart."""
    with ledger.readonly() as db:
        tasks = db.execute(text("""
            SELECT id, plugin, dispatch_spec ->> 'plugin_sha256', dispatch_spec ->> 'plugin_bundle_uri'
            FROM tasks ORDER BY id LIMIT 5001
        """)).all()
        jobs = db.execute(text("""
            SELECT task_id, envelope -> 'plugin' ->> 'name',
                envelope -> 'plugin' ->> 'sha256', envelope -> 'plugin' ->> 'bundle_uri'
            FROM jobs ORDER BY id LIMIT 10001
        """)).all()
    if len(tasks) > 5000 or len(jobs) > 10000:
        raise UpdateError("historical archive inventory cannot be safely established")
    refs = set()

    def check(name, sha, uri):
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name)
                or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)
                or uri != f"/api/v1/worker/plugins/{name}/{sha}.tar"):
            raise UpdateError("a retained plugin reference cannot be established")
        refs.add((name, sha))

    active = {item[0] for item in jobs}
    for _, name, sha, uri in jobs:
        check(name, sha, uri)
    for task, name, sha, uri in tasks:
        if sha or uri or task not in active:
            check(name, sha, uri)
    if len(refs) > 64:
        raise UpdateError("too many old plugin archives to establish safely")
    remaining = MAX_TOTAL_BYTES
    for name, sha in sorted(refs):
        remaining -= _restart_pin(plugins, name, sha, remaining)
    roster = plugins.release_compatibility_inventory()
    if not isinstance(roster, tuple):
        raise UpdateError("configured plugin inventory is not available")
    return {"pins": sorted(refs), "plugins": [asdict(item) for item in roster]}


def report(app, fence, profile, web_root, include_inventory):
    from .managed import check_web_slot

    identity = fence.expected
    origin = getattr(sys.modules.get("pivot_app.main"), "__file__", None)
    if not origin or Path(origin).resolve(strict=True) != web_root / "pivot_app" / "main.py":
        raise UpdateError("managed application did not load from the selected signed root")
    check_web_slot(web_root, identity.build_id)
    with app.state.ledger.readonly() as db:
        schema = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    runtime_ready = app.state.release_runtime_ready and app.state.release_sibling_ready
    value = {"instance": profile.installation, "pid": os.getpid(), "build_id": identity.build_id,
             "boot_id": identity.boot_id, "version": identity.version, "schema": schema,
             "assets_ok": True, "database_ok": True,
             "writes_enabled": fence.writes_enabled and runtime_ready,
             "accepts_new_work": fence.claims_enabled and runtime_ready}
    if include_inventory:
        try:
            value.update(inventory(app.state.ledger, app.state.plugins), inventory_ok=True)
        except (OSError, UpdateError):
            value["inventory_ok"] = False
    return value
