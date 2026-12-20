"""The small, path-free project identity persisted in existing JSON."""

import re

KEY_PATTERN = r"^[a-z][a-z0-9-]{1,39}$"
REV_PATTERN = r"^[0-9a-f]{40}$"


def valid_pin(value):
    return (
        isinstance(value, dict)
        and set(value) == {"key", "base_sha"}
        and isinstance(value["key"], str)
        and re.fullmatch(KEY_PATTERN, value["key"]) is not None
        and isinstance(value["base_sha"], str)
        and re.fullmatch(REV_PATTERN, value["base_sha"]) is not None
    )


def task_pin(job, task):
    pin = job.envelope.get("repo")
    if not valid_pin(pin) or pin["key"] != task.repo:
        return None
    declared = (task.dispatch_spec or {}).get("repo_pin")
    return pin if declared is None or pin == declared else None
