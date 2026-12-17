"""Plain-text release notes are named and pinned by the signed manifest."""
import hashlib
import json
from .manifest import UpdateError, canonical_json, strict_object

NOTES_PATH = "pivot_app/release_notes.json"
MAX_NOTES = 16384
GROUPS = ("features", "improvements", "fixes")


def read_notes(raw, expected, release):
    if not 0 < len(raw) <= MAX_NOTES or hashlib.sha256(raw).hexdigest() != expected:
        raise UpdateError("release notes integrity not proven")
    try:
        data = json.loads(raw, object_pairs_hook=strict_object)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise UpdateError("invalid release notes") from error
    if (not isinstance(data, dict) or set(data) != {"v", "build_id", "version", "locale", *GROUPS}
            or type(data["v"]) is not int or data["v"] != 1 or data["locale"] != "zh-CN"
            or (data["build_id"], data["version"]) != (release.build_id, release.version)
            or raw != canonical_json(data)):
        raise UpdateError("release notes do not identify the signed release")
    for group in GROUPS:
        rows = data[group]
        if not isinstance(rows, list) or len(rows) > 12 or any(
                not isinstance(row, str) or not 0 < len(row) <= 320
                or not row.isprintable() or row.strip() != row for row in rows):
            raise UpdateError("release notes exceed plain text bounds")
    return {group: tuple(data[group]) for group in GROUPS}
