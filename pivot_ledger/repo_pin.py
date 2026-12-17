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
    return (
        pin
        if valid_pin(pin) and pin == task.dispatch_spec.get("repo_pin") and pin["key"] == task.repo
        else None
    )
