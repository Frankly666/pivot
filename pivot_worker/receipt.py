"""Repair from genuine executor output only. Never invoke the command again."""
from typing import Any


def submit_completion(send, refuse, job, lease, final, refs, artifacts):
    def complete(detail):
        return send(job, lease, "completed", final.summary, detail, question=final.question, artifacts=refs)

    def correctable(ack: dict[str, Any]):
        return (ack.get("status") == "rejected_receipt" and not ack.get("cancel") and
                ack.get("reason") in {"empty_or_placeholder_conclusion", "no_action_without_checks_and_reason"})

    ack = complete(final.detail)
    if not correctable(ack):
        return ack
    reason = ack["reason"]
    risk = f"receipt_rejected:{reason}"
    detail = {**final.detail, "risks": [*(final.detail.get("risks") or []), risk]}
    points = list(detail.get("points") or [])
    for kind, _, body in artifacts:
        if kind != "report":
            continue
        try:
            lines = body.decode("utf-8", errors="strict")[:4096].splitlines()
        except UnicodeDecodeError:
            continue
        # Prefer substantive lines from the uploaded report over Markdown headings.
        points.extend(
            s.strip()[:240] for s in lines
            if s.strip() and not s.lstrip().startswith(("#", ">")) and set(s.strip()) not in ({"-"}, {"*"}, {"_"})
        )
        break
    detail["points"] = points[:12]
    repaired = complete(detail)
    if not correctable(repaired):
        return repaired
    repaired_risk = f"receipt_rejected:{repaired['reason']}"
    return refuse(job, lease, "回执补正未通过", f"回执补正仍被拒绝（{repaired['reason']}），未重复执行",
                  repaired_risk, artifacts=refs)
