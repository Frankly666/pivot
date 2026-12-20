def event_diff_fields(detail: dict | None) -> dict[str, object]:
    """Pull optional path/+N/−M from event.detail without inventing values.

    Recognized keys: path|file_path|file; additions; deletions.
    `changed_files` (int count) is NOT mapped to additions/deletions.
    """
    d = detail if isinstance(detail, dict) else {}
    out: dict[str, object] = {"path": None, "additions": None, "deletions": None}
    path = d.get("path")
    if path is None:
        path = d.get("file_path")
    if path is None:
        path = d.get("file")
    if isinstance(path, str) and path.strip():
        out["path"] = path.strip()
    for key in ("additions", "deletions"):
        val = d.get(key)
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            out[key] = val
        elif isinstance(val, float) and val == int(val):
            out[key] = int(val)
    return out


def event_payload(event: object) -> dict:
    """Return the already-redacted event payload for a projection helper."""
    value = getattr(event, "detail", None)
    return value if isinstance(value, dict) else {}


def is_reasoning_detail(detail: dict | None) -> bool:
    """True only for a worker event whose detail came from a real `type=thinking` frame."""
    return isinstance(detail, dict) and detail.get("kind") == "reasoning" and isinstance(detail.get("text"), str) and bool(detail["text"].strip())


def event_reasoning_fields(detail: dict | None) -> dict[str, object]:
    """Map the ledger's reasoning detail to TaskEventDto's own fields.

    `EventView.kind` is the *event* kind (progress/completed/...), so thinking gets
    `thinking` / `thinking_duration_ms` instead. Both are null when there was no
    thinking; `text` is redacted text at most 4000 chars, `duration_ms` a real span.
    """
    if not is_reasoning_detail(detail):
        return {"thinking": None, "thinking_duration_ms": None}
    assert isinstance(detail, dict)
    dur = detail.get("duration_ms")
    return {
        "thinking": detail["text"],
        "thinking_duration_ms": dur if isinstance(dur, int) and not isinstance(dur, bool) and dur >= 0 else None,
    }


def event_status_fields(detail: dict | None, task_state: str) -> dict[str, object]:
    """Expose when a coordination retry preserved a terminal delivery.

    The failure remains in the immutable event log, while the card's terminal
    state remains authoritative. The explicit flag lets clients present that
    audit row as historical context instead of a second, contradictory verdict.
    """
    d = detail if isinstance(detail, dict) else {}
    return {
        "superseded": bool(
            task_state == "done"
            and d.get("stage") == "汇总"
            and d.get("retry") is True
            and d.get("preserved") is True
        ),
    }
