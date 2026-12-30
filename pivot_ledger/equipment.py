from __future__ import annotations
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from pivot_ledger import schema as S
from pivot_ledger.types import canonical_json, sha256_text
CAPABILITY_NS = "capability"
EQUIPMENT_NS = "task_equipment"
EQUIPMENT_KINDS = ("skill", "mcp", "tool")
ACCESS_TIERS = ("readonly", "worktree", "external")

tier_rank = ACCESS_TIERS.index

def capability_key(kind: str, slug: str) -> str:
    return f"{kind}:{slug}"

def ref_key(ref: dict[str, Any]) -> tuple[str, str]:
    return str(ref.get("kind")), str(ref.get("slug"))

def may_carry(ref: dict[str, Any], *, access: str, executor: str) -> bool:
    tier = str(ref.get("access_tier") or "readonly")
    return not (ref.get("kind") == "mcp" and access == "readonly") and tier in ACCESS_TIERS and tier_rank(tier) <= tier_rank(access) and (not ref.get("executors") or executor in ref["executors"])

def library_entries(db: Session) -> dict[str, dict[str, Any]]:
    rows = db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS)).all()
    return {capability_key(e["kind"], e["slug"]): e for row in rows if (e := dict(row.value or {})).get("kind") in EQUIPMENT_KINDS and e.get("slug") and e.get("access_tier") in ACCESS_TIERS and e.get("sha256")}

def task_overrides(db: Session, task_id: str | None) -> list[dict[str, Any]]:
    row = db.get(S.Setting, (EQUIPMENT_NS, task_id)) if task_id else None
    return [{k: str(item.get(k)) for k in ("op", "kind", "slug")} for item in ((row.value or {}).get("items", []) if row else []) if isinstance(item, dict) and item.get("op") in {"add", "remove"}]

def _ref(entry: dict[str, Any], source: str) -> dict[str, Any]:
    ref = {k: entry[k] for k in ("kind", "slug", "sha256", "access_tier")}
    ref["source"] = source
    if entry["kind"] in entry:
        ref["definition"] = entry[entry["kind"]]
    return ref

def apply_overrides(refs: list[dict[str, Any]], library: dict[str, dict[str, Any]], overrides: list[dict[str, Any]], *, access: str, executor: str) -> list[dict[str, Any]]:
    out = list(refs)
    for item in overrides:
        key = (item["kind"], item["slug"])
        out = [ref for ref in out if ref_key(ref) != key]
        entry = library.get(capability_key(*key))
        if item["op"] == "add" and entry and entry.get("enabled", True) and may_carry(entry, access=access, executor=executor):
            out.append(_ref(entry, "override"))
    return out

def resolve_task_equipment(
    db: Session, *, access: str, executor: str, previous: list[dict[str, Any]] | None = None,
    selected=(), task_id: str | None = None, template: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    library = library_entries(db)
    if previous is not None:
        base = [
            dict(ref) for ref in previous
            if (entry := library.get(capability_key(*ref_key(ref)))) and entry.get("enabled", True)
            and may_carry(ref, access=access, executor=executor)
            and may_carry(entry, access=access, executor=executor)
        ]
    elif template is None:
        base = [
            _ref(entry, "selected" if key in selected else "auto") for key, entry in sorted(library.items())
            if entry.get("enabled", True) and (entry.get("auto_attach", True) or key in selected)
            and may_carry(entry, access=access, executor=executor)
        ]
    else:
        tpl_keys = set(template.get("equipment") or ())
        sel_keys = set(selected or ())
        inherit = bool(template.get("inherit_global_auto_attach"))
        base = []
        for key, entry in sorted(library.items()):
            if not entry.get("enabled", True):
                continue
            source = "selected" if key in sel_keys else "template" if key in tpl_keys else "auto"
            if source == "auto" and not (inherit and entry.get("auto_attach", True)):
                continue
            if may_carry(entry, access=access, executor=executor):
                base.append(_ref(entry, source))
    return apply_overrides(base, library, task_overrides(db, task_id), access=access, executor=executor)

def equipment_digest(equipment: list[dict[str, Any]] | None) -> str | None:
    return sha256_text(canonical_json([{k: ref.get(k) for k in ("kind", "slug", "sha256")} for ref in equipment or []])) if equipment else None
