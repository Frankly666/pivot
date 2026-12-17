"""Isolated ASGI checks for the source-update gate; no real owner system or executor."""

import json
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from pivot_app.api import source_updates as updates
from tools.source_update_gate import make_router


_ORIGIN = "http://testserver"
_BASE = "/api/v1/user/source-update/"
_PREVIEW = updates.SourceUpdatePreview(
    instance_id="fixture-instance",
    current_tag="v1.0.0", current_commit="a" * 40, target_tag="v1.1.0", target_commit="b" * 40,
    notes="Example only; no deployment executor.", risk="non_breaking",
)


class SourceUpdateRoutesTests(unittest.TestCase):
    def setUp(self):
        self.preview = self.fresh = _PREVIEW
        self.revalidate_calls = 0
        self.barrier = None
        self.app = FastAPI()

        def verify_fixture_owner(request):
            # Solely an isolated test fixture; never infer real owner from an HTTP header.
            credential = request.cookies.get("fixture-session")
            return credential if credential in {"owner-a", "owner-b"} else None

        def revalidate():
            self.revalidate_calls += 1
            if self.barrier:
                self.barrier.wait(3)
            return self.fresh

        self.app.include_router(updates.source_update_router(
            deployment_origin=_ORIGIN, verify_owner=verify_fixture_owner,
            preview=lambda: self.preview, revalidate=revalidate,
        ))
        self.client = TestClient(self.app)

    def post(self, route, *, body=None, raw=None, owner="owner-a", origin=_ORIGIN, fetch="same-origin", extra=None):
        h = {"Content-Type": "application/json"}
        if owner:
            h["Cookie"] = f"fixture-session={owner}"
        if origin is not None:
            h["Origin"] = origin
        if fetch is not None:
            h["Sec-Fetch-Site"] = fetch
        h.update(extra or {})
        return self.client.post(_BASE + route, headers=h,
                                content=json.dumps({} if body is None else body) if raw is None else raw)

    def ticket(self):
        result = self.post("prepare")
        self.assertEqual(result.status_code, 200, result.text)
        payload = result.json()
        self.assertEqual(payload["state"], "awaiting_confirmation")
        self.assertFalse(payload["update_started"])
        self.assertEqual(payload["preview"]["target_commit"], _PREVIEW.target_commit)
        self.assertEqual(result.headers["cache-control"], "no-store")
        return payload["id"]

    def test_routes_opt_in_and_post_only(self):
        self.assertEqual(TestClient(FastAPI()).post(_BASE + "prepare", json={}).status_code, 404)
        self.assertEqual(self.client.get(_BASE + "prepare").status_code, 405)
        self.assertEqual(self.client.get(_BASE + "confirm").status_code, 405)

    def test_same_origin_and_authenticated_owner_not_forwarding_headers(self):
        for origin in (None, "http://other.example", "https://testserver", "null"):
            with self.subTest(origin=origin):
                self.assertEqual(self.post("prepare", origin=origin, extra={"Host": "other.example",
                                 "X-Forwarded-Proto": "https"}).status_code, 403)
        self.assertEqual(self.post("prepare", fetch="same-site").status_code, 403)
        self.assertEqual(self.post("prepare", owner=None, extra={
            "X-Owner": "owner-a", "X-Admin-Token": "test-admin-token"}).status_code, 401)
        self.assertEqual(self.revalidate_calls, 0)

    def test_arguments_disallowed_and_revalidation_not_called_by_invalid_requests(self):
        self.assertEqual(self.post("prepare", body={"url": "https://not-used.invalid"}).status_code, 400)
        self.assertEqual(self.post("prepare?tag=v1.2.0").status_code, 400)
        ticket = self.ticket()
        for raw in (
            '{"id": "%s", "sha": "unused"}' % ticket, '{"id": "%s", "id": "%s"}' % (ticket, ticket),
            '{"id": "' + "a" * 160 + '"}', '{"id": 42}', "[]",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(self.post("confirm", raw=raw).status_code, 400)
        self.assertEqual(self.post("confirm", body={"id": ticket}, extra={
            "Content-Type": "text/plain"}).status_code, 400)
        self.assertEqual(self.revalidate_calls, 0)

    def test_immutable_binding_same_owner_only_and_success_does_not_act(self):
        ticket = self.ticket()
        self.assertEqual(self.post("confirm", body={"id": ticket}, owner="owner-b").status_code, 409)
        self.assertEqual(self.post("confirm", body={"id": ticket}, fetch="cross-site").status_code, 403)
        self.assertEqual(self.revalidate_calls, 0)
        result = self.post("confirm", body={"id": ticket})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"state": "verified", "update_started": False})
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertEqual(self.post("confirm", body={"id": ticket}).status_code, 409)
        self.assertEqual(self.revalidate_calls, 1)

    def test_no_trusted_candidate_or_unsupported_risks_are_unavailable(self):
        for candidate in (None, replace(_PREVIEW, risk="unknown"), replace(_PREVIEW, risk="breaking"),
                          replace(_PREVIEW, target_tag="v1.1.0-rc.1"), replace(_PREVIEW, target_commit="abc")):
            self.preview = candidate
            result = self.post("prepare")
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json(), {"state": "unavailable", "update_started": False})

    def test_revalidates_all_displayed_version_risk_instance_and_notes_fields(self):
        for drift in (None, replace(_PREVIEW, current_commit="c" * 40),
                      replace(_PREVIEW, instance_id="new-instance"), replace(_PREVIEW, target_tag="v1.2.0"),
                      replace(_PREVIEW, target_commit="d" * 40), replace(_PREVIEW, notes="New notes"),
                      replace(_PREVIEW, risk="breaking")):
            ticket = self.ticket()
            self.fresh = drift
            reply = self.post("confirm", body={"id": ticket})
            self.assertEqual(reply.status_code, 503)
            self.assertFalse(reply.json()["update_started"])
            self.fresh = _PREVIEW
            self.assertEqual(self.post("confirm", body={"id": ticket}).status_code, 409)

    def test_expiry_and_bounded_pending_capacity(self):
        with patch.object(updates, "_MAX_PENDING", 1), patch.object(updates.time, "monotonic") as clock:
            clock.return_value = 100
            ticket = self.ticket()
            self.assertEqual(self.post("prepare").status_code, 429)
            clock.return_value = 100 + updates._TTL
            self.assertEqual(self.post("confirm", body={"id": ticket}).status_code, 409)
            self.assertNotEqual(self.ticket(), ticket)
        self.assertEqual(self.revalidate_calls, 0)

    def test_concurrent_confirm_consumes_exactly_once(self):
        ticket = self.ticket()
        self.barrier = threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.post, "confirm", body={"id": ticket}) for _ in range(2)]
            outcomes = sorted(job.result(timeout=6).status_code for job in jobs)
        self.assertEqual(outcomes, [200, 409])


class SourceUpdateControllerTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Mock(installed=(_PREVIEW.current_tag, _PREVIEW.current_commit))
        self.monitor.candidate_details.return_value = (
            _PREVIEW.target_tag, _PREVIEW.target_commit, _PREVIEW.notes, _PREVIEW.risk
        )
        self.submit = Mock(return_value=True)
        key = secrets.token_urlsafe(32)
        self.headers = {"origin": _ORIGIN, "x-pivot-owner-session": "owner-session-01",
                        "x-pivot-update-key": key}
        self.app = FastAPI()
        self.app.include_router(make_router(monitor=self.monitor, origin=_ORIGIN, owner_key=key,
                                            instance_id=_PREVIEW.instance_id, submit=self.submit))
        self.client = TestClient(self.app, client=("127.0.0.1", 55555), headers=self.headers)
        self.addCleanup(self.client.close)

    def prepare(self):
        res = self.client.post(_BASE + "prepare", json={})
        self.assertEqual(res.status_code, 200)
        self.monitor.candidate_details.assert_called_with(fresh=False)
        return res.json()["id"]

    def test_only_the_local_authenticated_gateway_may_prepare(self):
        with TestClient(self.app, headers=self.headers) as remote:
            res = remote.post(_BASE + "prepare", json={}, headers={"X-Forwarded-For": "127.0.0.1"})
            self.assertEqual(res.status_code, 401)
        for override in ({"host": "other"}, {"x-pivot-owner-session": ""},
                         {"x-pivot-update-key": "wrong"}, {"x-pivot-owner-session": "owner, other"}):
            self.assertEqual(self.client.post(_BASE + "prepare", json={}, headers=override).status_code, 401)
        self.monitor.candidate_details.assert_not_called()
        self.submit.assert_not_called()

    def test_ticket_bound_to_owner_and_submit_called_only_once(self):
        body = {"id": self.prepare()}
        route = _BASE + "confirm"
        self.assertEqual(self.client.post(route, json=body,
                                          headers={"x-pivot-owner-session": "owner-session-02"}).status_code, 409)
        self.submit.assert_not_called()
        result = self.client.post(route, json=body)
        self.assertEqual(result.status_code, 202)
        self.assertEqual(result.json(), {"state": "accepted", "update_started": True})
        self.monitor.candidate_details.assert_called_with(fresh=True)
        self.assertEqual(self.client.post(route, json=body).status_code, 409)
        self.submit.assert_called_once_with(_PREVIEW)

    def test_reversible_breaking_update_requires_explicit_acknowledgment(self):
        data = self.monitor.candidate_details.return_value
        self.monitor.candidate_details.return_value = (*data[:3], "breaking_reversible")
        body = {"id": self.prepare()}
        route = _BASE + "confirm"
        self.assertEqual(self.client.post(route, json=body).status_code, 409)
        for value in (1, "yes", False):
            self.assertEqual(self.client.post(route, json={**body, "acknowledge_breaking": value}).status_code, 400)
        self.submit.assert_not_called()
        self.assertEqual(self.client.post(route, json={**body, "acknowledge_breaking": True}).status_code, 202)
        self.submit.assert_called_once_with(replace(_PREVIEW, risk="breaking_reversible"))

    def test_drift_busy_and_error_cannot_claim_start(self):
        route = _BASE + "confirm"
        ticket = self.prepare()
        self.monitor.candidate_details.return_value = None
        self.assertEqual(self.client.post(route, json={"id": ticket}).status_code, 503)
        self.submit.assert_not_called()
        self.monitor.candidate_details.return_value = (
            _PREVIEW.target_tag, _PREVIEW.target_commit, _PREVIEW.notes, _PREVIEW.risk
        )
        self.submit.side_effect = [False, RuntimeError("sensitive failure")]
        for code in (409, 503):
            body = {"id": self.prepare()}
            result = self.client.post(route, json=body)
            self.assertEqual(result.status_code, code)
            self.assertFalse(result.json()["update_started"])
            self.assertNotIn("sensitive", result.text)
            self.assertEqual(self.client.post(route, json=body).status_code, 409)


if __name__ == "__main__":
    unittest.main()
