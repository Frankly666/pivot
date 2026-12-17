"""Connect the local deployment controller to the existing owner confirmation API."""

import hmac
import re
from urllib.parse import urlsplit

from pivot_app.api.source_updates import SourceUpdatePreview, source_update_router


def make_router(*, monitor, origin, owner_key, instance_id, submit):
    """Only a trusted loopback ingress may inject these headers after owner authentication.

    Run the backend with proxy_headers=False. The gateway must strip client
    assertions and inject the dedicated update key on these two routes only.
    """
    if not callable(submit) or type(owner_key) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", owner_key):
        raise ValueError("Trusted update ingress and controller required")
    host = urlsplit(origin).netloc
    secret = owner_key.encode("ascii")

    def verify_owner(request):
        if not request.client or request.client.host not in ("127.0.0.1", "::1"):
            return None
        headers = request.headers
        keys = headers.getlist("x-pivot-update-key")
        sessions = headers.getlist("x-pivot-owner-session")
        if (headers.getlist("host") != [host] or len(keys) != 1
                or not hmac.compare_digest(secret, keys[0].encode())
                or len(sessions) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", sessions[0])):
            return None
        return hmac.digest(secret, sessions[0].encode(), "sha256").hex()

    def preview(*, fresh=False):
        details = monitor.candidate_details(fresh=fresh)
        if details is None:
            return None
        return SourceUpdatePreview(instance_id, *monitor.installed, *details)

    return source_update_router(deployment_origin=origin, verify_owner=verify_owner, preview=preview,
                                revalidate=lambda: preview(fresh=True), submit=submit)
