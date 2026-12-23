"""Repair from genuine executor output only. Never invoke the command again."""
import hashlib
import json
import logging
import os
import tempfile
import time
from http.client import IncompleteRead
from typing import Any

LOG = logging.getLogger(__name__)


def _pending(cfg):
    identity = f"{cfg.server_url.rstrip('/')}\n{cfg.worker_id}".encode()
    return cfg.state_dir / "receipts" / hashlib.sha256(identity).hexdigest()


def _save(cfg, event, lease):
    directory = _pending(cfg)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / (event["event_id"] + ".json")
    # The lease is short-lived. Never copy Worker credentials into a receipt.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory, delete=False) as stream:
        try:
            json.dump({"event": event, "lease": lease}, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(stream.name, path)
        finally:
            if os.path.exists(stream.name):
                os.unlink(stream.name)
    return path


def send_terminal(cfg, client, event, lease):
    try:
        path = _save(cfg, event, lease)
    except OSError:
        LOG.warning("Receipt storage unavailable for %s, attempting delivery", event["event_id"], exc_info=True)
        path = None
    try:
        ack = client.send_event(event, lease_token=lease)
    except (OSError, IncompleteRead):
        ack = client.send_event(event, lease_token=lease)
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            LOG.warning("Could not remove acknowledged receipt %s", event["event_id"])
    return ack


def replay_pending(cfg, client):
    """Re-submit the original event only. The Ledger checks identity, fence and expiry."""
    directory = _pending(cfg)
    for path in sorted(directory.glob("evt_*.json"))[:4]:
        try:
            if time.time() - path.stat().st_mtime > 300:
                LOG.warning("Receipt expired before confirmation: %s", path.stem)
                path.unlink(missing_ok=True)
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            event = record["event"]
            if event["event_id"] != path.stem:
                raise ValueError("receipt identity changed")
            ack = client.send_event(event, lease_token=record["lease"])
            if ack.get("status") not in {"accepted", "duplicate"}:
                LOG.warning("Receipt %s refused: %s", path.stem, ack.get("status"))
            path.unlink(missing_ok=True)
        except (OSError, RuntimeError, IncompleteRead):
            LOG.warning("Receipt delivery deferred for %s", path.stem)
            break
        except (KeyError, ValueError, TypeError):
            LOG.error("Invalid receipt for %s, awaiting expiry", path.stem)



def submit_completion(send, refuse, job, lease, final, refs, artifacts):
    def complete(detail):
        return send(job, lease, "completed", final.summary, detail, question=final.question, artifacts=refs)

    def settle(ack):
        reason = ack.get("reason")
        if (ack.get("status") == "rejected_receipt" and not ack.get("cancel")
                and reason in {"source_report_mismatch", "missing_required_report"}):
            return refuse(job, lease, "交付材料未通过核对", f"交付材料未通过核对（{reason}），未重复执行",
                          f"receipt_rejected:{reason}", artifacts=refs)
        return ack

    def correctable(ack: dict[str, Any]):
        return (ack.get("status") == "rejected_receipt" and not ack.get("cancel") and
                ack.get("reason") in {"empty_or_placeholder_conclusion", "no_action_without_checks_and_reason"})

    ack = settle(complete(final.detail))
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
    repaired = settle(complete(detail))
    if not correctable(repaired):
        return repaired
    repaired_risk = f"receipt_rejected:{repaired['reason']}"
    return refuse(job, lease, "回执补正未通过", f"回执补正仍被拒绝（{repaired['reason']}），未重复执行",
                  repaired_risk, artifacts=refs)
