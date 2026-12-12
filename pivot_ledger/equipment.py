"""Task equipment: which library capabilities ride along with a job (ADR-0006 §4, §6, §8).

A capability lives in `settings(namespace="capability", key="<kind>:<slug>")`. A job carries only
references, frozen into `jobs.envelope["equipment"]` by the single assembly point `resolve_task_equipment`.
"""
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
DEFAULT_ACCESS_TIER = {"skill": "readonly", "mcp": "worktree", "tool": "worktree"}


def tier_rank(tier: str) -> int:
    return ACCESS_TIERS.index(tier)


def capability_key(kind: str, slug: str) -> str:
    return f"{kind}:{slug}"


def ref_key(ref: dict[str, Any]) -> tuple[str, str]:
    return str(ref.get("kind")), str(ref.get("slug"))


def may_carry(ref: dict[str, Any], *, access: str, executor: str) -> bool:
    """A reference rides with a task only when its tier fits the task, and a readonly task never carries an MCP.

    `executors` on a reference is the capability's own list; an empty or missing list means every executor.
    """
    if ref.get("kind") == "mcp" and access == "readonly":
        return False
    tier = str(ref.get("access_tier") or "readonly")
    if tier not in ACCESS_TIERS or tier_rank(tier) > tier_rank(access):
        return False
    executors = ref.get("executors") or []
    return not executors or executor in executors


def library_entries(db: Session) -> dict[str, dict[str, Any]]:
    """Every well-formed capability row, by `<kind>:<slug>`."""
    out: dict[str, dict[str, Any]] = {}
    for row in db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS)).all():
        entry = dict(row.value or {})
        if entry.get("kind") in EQUIPMENT_KINDS and entry.get("slug") and entry.get("access_tier") in ACCESS_TIERS and entry.get("sha256"):
            out[capability_key(entry["kind"], entry["slug"])] = entry
    return out


def task_overrides(db: Session, task_id: str | None) -> list[dict[str, Any]]:
    """This task's own add/remove decisions, oldest first (ADR-0006 §8.3)."""
    if not task_id:
        return []
    row = db.get(S.Setting, (EQUIPMENT_NS, task_id))
    items = (row.value or {}).get("items") if row is not None else None
    return [{"op": str(i.get("op")), "kind": str(i.get("kind")), "slug": str(i.get("slug"))} for i in (items or []) if isinstance(i, dict) and i.get("op") in {"add", "remove"}]


def apply_overrides(refs: list[dict[str, Any]], library: dict[str, dict[str, Any]], overrides: list[dict[str, Any]], *, access: str, executor: str) -> list[dict[str, Any]]:
    """Fold the task's decisions onto a reference list; a decision later in the list wins over an earlier one."""
    out = list(refs)
    for item in overrides:
        key = (item["kind"], item["slug"])
        out = [r for r in out if ref_key(r) != key]
        if item["op"] != "add":
            continue
        entry = library.get(capability_key(*key))
        # A removed, disabled or out-of-tier capability is skipped silently: an override can never widen
        # what the task's access allows (may_carry), and it cannot resurrect something that is gone.
        if entry is not None and entry.get("enabled", True) and may_carry({**entry, "kind": key[0], "slug": key[1]}, access=access, executor=executor):
            out.append(_ref(entry, "override"))
    return out


def _ref(entry: dict[str, Any], source: str) -> dict[str, Any]:
    """A reference carries kind, slug and digest. An mcp/tool definition is frozen in with it: the text of a
    skill is fetched by digest, but a definition is small, and freezing it keeps a job runnable after the
    library entry changes or is deleted. It holds key names only, never a credential value."""
    ref: dict[str, Any] = {"kind": entry["kind"], "slug": entry["slug"], "sha256": entry["sha256"], "access_tier": entry["access_tier"], "source": source}
    if entry["kind"] in entry:
        ref["definition"] = entry[entry["kind"]]
    return ref


def resolve_task_equipment(db: Session, *, access: str, executor: str, previous: list[dict[str, Any]] | None = None, selected=(), task_id: str | None = None) -> list[dict[str, Any]]:
    """The single assembly point (ADR-0006 §8.2); every path that writes a job envelope calls this.

    `previous is None` assembles from the library (first dispatch, followup). Otherwise the previous job's
    frozen references are the base (continuation, rework): they keep the digest they were frozen with, even
    when the library entry has since changed, except that a disabled or deleted one drops out.
    """
    library = library_entries(db)
    if previous is None:
        base = [_ref(library[key], "selected" if key in selected else "auto") for key in sorted(library) if library[key].get("enabled", True) and (library[key].get("auto_attach", True) or key in selected) and may_carry(library[key], access=access, executor=executor)]
    else:
        base = []
        for ref in previous:
            entry = library.get(capability_key(*ref_key(ref)))
            if entry is None or not entry.get("enabled", True) or not may_carry(ref, access=access, executor=executor) or not may_carry(entry, access=access, executor=executor):
                continue
            # The previous digest is kept for a skill, so the next round reads the text the task started with.
            base.append(dict(ref))
    return apply_overrides(base, library, task_overrides(db, task_id), access=access, executor=executor)


def equipment_digest(equipment: list[dict[str, Any]] | None) -> str | None:
    """What an external approval is bound to (ADR-0006 §9): kind, slug and digest of every reference, in order."""
    refs = [{"kind": r.get("kind"), "slug": r.get("slug"), "sha256": r.get("sha256")} for r in (equipment or [])]
    return sha256_text(canonical_json(refs)) if refs else None
