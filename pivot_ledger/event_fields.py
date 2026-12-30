def event_diff_fields(detail: dict | None) -> dict[str, object]:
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


def event_template_fields(payload: dict, envelope: dict | None) -> dict[str, str | None]:
    tpl = (envelope or {}).get('template') or {}
    return {f'template_{key}': tpl.get(key) or payload.get(f'template_{key}') for key in ('slug', 'name')}


def event_payload(event: object) -> dict:
    value = getattr(event, "detail", None)
    return value if isinstance(value, dict) else {}


def is_reasoning_detail(detail: dict | None) -> bool:
    return isinstance(detail, dict) and detail.get("kind") == "reasoning" and isinstance(detail.get("text"), str) and bool(detail["text"].strip())


def event_reasoning_fields(detail: dict | None) -> dict[str, object]:
    if not is_reasoning_detail(detail):
        return {"thinking": None, "thinking_duration_ms": None}
    assert isinstance(detail, dict)
    dur = detail.get("duration_ms")
    return {
        "thinking": detail["text"],
        "thinking_duration_ms": dur if isinstance(dur, int) and not isinstance(dur, bool) and dur >= 0 else None,
    }


def event_status_fields(detail: dict | None, task_state: str) -> dict[str, object]:
    d = detail if isinstance(detail, dict) else {}
    return {
        "superseded": bool(
            task_state == "done"
            and d.get("stage") == "汇总"
            and d.get("retry") is True
            and d.get("preserved") is True
        ),
    }
