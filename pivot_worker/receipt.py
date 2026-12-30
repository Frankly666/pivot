import hashlib
import json
import logging
import os
import tempfile
import time
from http.client import IncompleteRead

LOG = logging.getLogger(__name__)
_REPAIRABLE = {"empty_or_placeholder_conclusion", "no_action_without_checks_and_reason"}
_PERMANENT = {"source_report_mismatch", "missing_required_report"}


def _pending(cfg):
    identity = f"{cfg.server_url.rstrip('/')}\n{cfg.worker_id}".encode()
    return cfg.state_dir / "receipts" / hashlib.sha256(identity).hexdigest()


def _save(cfg, event, lease):
    directory = _pending(cfg)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{event['event_id']}.json"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory, delete=False) as stream:
        json.dump({"event": event, "lease": lease}, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
        os.replace(stream.name, path)
    return path


def _deliver(client, event, lease):
    try:
        return client.send_event(event, lease_token=lease)
    except (OSError, IncompleteRead):
        return client.send_event(event, lease_token=lease)


def send_terminal(cfg, client, event, lease):
    try:
        path = _save(cfg, event, lease)
    except OSError:
        LOG.warning("Receipt storage unavailable for %s, attempting delivery", event["event_id"], exc_info=True)
        path = None
    ack = _deliver(client, event, lease)
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            LOG.warning("Could not remove acknowledged receipt %s", event["event_id"])
    return ack


def replay_pending(cfg, client):
    for path in sorted(_pending(cfg).glob("evt_*.json"))[:4]:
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


def _complete(send, job, lease, final, refs, detail):
    return send(job, lease, "completed", final.summary, detail, question=final.question, artifacts=refs)


def _settle(ack, refuse, job, lease, refs):
    reason = ack.get("reason")
    if ack.get("status") == "rejected_receipt" and not ack.get("cancel") and reason in _PERMANENT:
        return refuse(job, lease, "交付材料未通过核对", f"交付材料未通过核对（{reason}），未重复执行", f"receipt_rejected:{reason}", artifacts=refs)
    return ack


def _correctable(ack):
    return ack.get("status") == "rejected_receipt" and not ack.get("cancel") and ack.get("reason") in _REPAIRABLE


def _points(detail, artifacts):
    points = list(detail.get("points") or [])
    for kind, _title, body in artifacts:
        if kind != "report":
            continue
        try:
            lines = body.decode("utf-8", errors="strict")[:4096].splitlines()
        except UnicodeDecodeError:
            continue
        points.extend(s.strip()[:240] for s in lines if s.strip() and not s.lstrip().startswith(("#", ">")) and set(s.strip()) not in ({"-"}, {"*"}, {"_"}))
        break
    return points[:12]


def submit_completion(send, refuse, job, lease, final, refs, artifacts):
    ack = _settle(_complete(send, job, lease, final, refs, final.detail), refuse, job, lease, refs)
    if not _correctable(ack):
        return ack
    reason = ack["reason"]
    detail = {**final.detail, "risks": [*(final.detail.get("risks") or []), f"receipt_rejected:{reason}"]}
    detail["points"] = _points(detail, artifacts)
    repaired = _settle(_complete(send, job, lease, final, refs, detail), refuse, job, lease, refs)
    if not _correctable(repaired):
        return repaired
    reason = repaired["reason"]
    return refuse(job, lease, "回执补正未通过", f"回执补正仍被拒绝（{reason}），未重复执行", f"receipt_rejected:{reason}", artifacts=refs)
