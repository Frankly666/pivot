"""Pluggable Receipt & Delivery Policy Seam for pivot_ledger (Capability Seam #2).

Separates domain-specific report/review wording rules from the immutable core
ledger state machine. Callers or PluginHost may supply a custom ReceiptPolicy
via `Ledger(..., receipt_policy=...)` without modifying `guard.py` or `coordination.py`.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from sqlalchemy.orm import Session


@runtime_checkable
class ReceiptPolicy(Protocol):
    """Pure, stateless evaluation contract invoked under Ledger locks."""

    def hold_review_revision(self, task: Any) -> int | None:
        """Return active review revision if this task enforces hold-review policy."""
        ...

    def check_receipt(
        self,
        db: Session,
        job: Any,
        task: Any | None,
        summary: str,
        detail: dict[str, Any],
        artifacts: list[Any],
        *,
        hold_review: bool,
        base_error: str | None,
    ) -> str | None:
        """Return rejection reason string or None when receipt is acceptable."""
        ...

    def evaluate_delivery(
        self,
        db: Session,
        task: Any,
        plan: Any,
        successes: dict[str, Any],
        missing: list[str],
        *,
        hold_review: bool,
        review_revision: int | None,
    ) -> tuple[str, str] | None:
        """Optionally override ('done'|'ask'|'fail', reply) for specialized review tasks."""
        ...


class DefaultReceiptPolicy:
    """Default policy preserving all existing release-assessment and source-report rules."""

    def hold_review_revision(self, task: Any) -> int | None:
        from pivot_ledger.release_assessment import rollback_review_revision
        return rollback_review_revision(task)

    def check_receipt(
        self,
        db: Session,
        job: Any,
        task: Any | None,
        summary: str,
        detail: dict[str, Any],
        artifacts: list[Any],
        *,
        hold_review: bool,
        base_error: str | None,
    ) -> str | None:
        error = base_error
        if task is not None and not hold_review:
            from pivot_ledger.requirements import read_report
            from pivot_ledger.source_reports import expected

            if proof := expected(db, task, job):
                if len(artifacts) == 1 and read_report(
                    db, artifacts[0].model_dump(), source=(proof, summary, detail)
                ):
                    return None
                return error or "source_report_mismatch"
        if hold_review:
            from pivot_ledger.release_assessment import receipt_without_observed_gap, reports_observed_gap
            from pivot_ledger.requirements import read_report

            if error == "no_action_without_checks_and_reason" and any(
                reports_observed_gap(read_report(db, a.model_dump(), hold_review=True)) for a in artifacts
            ):
                error = receipt_without_observed_gap(summary, detail)
        if error == "empty_or_placeholder_conclusion" and summary.strip() and artifacts:
            from pivot_ledger.requirements import read_report

            headline = detail.get("headline")
            allow_scalar = not hold_review and (not headline or headline == summary[:80])
            if any(
                read_report(db, a.model_dump(), allow_scalar=allow_scalar, scalar_summary=summary)
                for a in artifacts
            ):
                return None
        return error

    def evaluate_delivery(
        self,
        db: Session,
        task: Any,
        plan: Any,
        successes: dict[str, Any],
        missing: list[str],
        *,
        hold_review: bool,
        review_revision: int | None,
    ) -> tuple[str, str] | None:
        if hold_review:
            from pivot_ledger.release_assessment import HOLD_SUMMARY, REVISION_HOLD, UNCLEAR_HOLD

            if missing == [UNCLEAR_HOLD]:
                return ("ask", UNCLEAR_HOLD)
            if missing and (review_revision or 0) > 1:
                return ("ask", REVISION_HOLD)
            if missing:
                return ("fail", "验收报告未通过证据核对：" + "；".join(missing)[:175])
            return ("done", HOLD_SUMMARY)
        if len(successes) == 1 and not missing:
            from pivot_ledger.delivery import reports
            from pivot_ledger.redact import redact_text
            from pivot_ledger.requirements import job_report
            from pivot_ledger.source_reports import expected

            (job,) = successes.values()
            if proof := expected(db, task, job):
                refs = reports(db, job)
                body = job_report(db, task, job, refs[0], proof=proof) if len(refs) == 1 else ""
                if not body:
                    return ("ask", "未能核实本次交付的报告原件，请检查产物。")
                return ("done", redact_text(body, field="turn.text"))
        return None


DEFAULT_RECEIPT_POLICY = DefaultReceiptPolicy()


def active_receipt_policy(db: Session) -> ReceiptPolicy:
    return db.info.get("receipt_policy") or DEFAULT_RECEIPT_POLICY
