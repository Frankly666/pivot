"""Loopback CLI settings. Read only the credential needed for this operation."""

import os
import re


def client_settings(dispatch: bool) -> tuple[int, str]:
    port = os.environ.get("PIVOT_SUPER_AGENT_PORT", "18761")
    query = os.environ.get("PIVOT_SUPER_AGENT_QUERY_TOKEN", "")
    write = os.environ.get("PIVOT_SUPER_AGENT_DISPATCH_TOKEN", "")
    if not re.fullmatch(r"[1-9][0-9]{3,4}", port) or not 1024 <= int(port) <= 65535 or int(port) == 8441:
        raise ValueError
    token = write if dispatch else query
    if query == write or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError
    return int(port), token


def contains_local_secret(goal: str) -> bool:
    return any(token and token in goal for token in (
        os.environ.get("PIVOT_SUPER_AGENT_QUERY_TOKEN"),
        os.environ.get("PIVOT_SUPER_AGENT_DISPATCH_TOKEN"),
    ))
