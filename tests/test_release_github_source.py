"""Public release transport contracts without real GitHub requests or production keys."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import hashlib
from io import BytesIO
import json
import os
import tarfile
from threading import Barrier, local
from types import SimpleNamespace
from urllib.error import HTTPError

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from pivot_release_update import artifact, control, discovery, github_source as gh
from pivot_release_update.manifest import Release, UpdateError, authenticate, canonical_json
from pivot_release_update.notes import NOTES_PATH
from pivot_release_update.supervisor import Health, ReleaseSupervisor, State
from tests.test_release_transport import Response, immediate_update

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
OLD = Release("1.0.0", "a" * 40, 1, "pg-1", 1)
SIGNER = Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33)))  # Disposable fixture only.
PUBLIC = SIGNER.public_key().public_bytes_raw()
FOUNDATION = "d" * 64
ASSET_BASE = "https://github.com/Frankly666/pivot-agent-console/releases/download"
CDN_BASE = "https://release-assets.githubusercontent.com/github-production-release-asset/1487027785"
CDN_URL = CDN_BASE + "/11111111-2222-3333-4444-555555555555?sig=not-a-real-cdn-secret"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def package(files):
    out = BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for path, raw in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(raw)
            archive.addfile(info, BytesIO(raw))
    return out.getvalue()


def signed(build="b", sequence=2, *, now=NOW, signer=SIGNER):
    build_id, version = build * 40, f"1.{sequence - 1}.0"
    compat = canonical_json(dict(v=1, build_id=build_id, apis=[], runners=[], renderers=[], builtins=[]))
    foundation = canonical_json(dict(v=1, base_sha256=FOUNDATION))
    notes = canonical_json(dict(v=1, build_id=build_id, version=version, locale="zh-CN",
                                features=[f"合成验证 {build_id[0]}"], improvements=[], fixes=[]))
    files = {
        **{f"{root}/__init__.py": b"" for root in control.SLOT_ROOTS},
        "pivot_app/main.py": b"fixture",
        "frontend/dist/index.html": b"fixture",
        "frontend/dist/assets/index.js": b"fixture",
        discovery.COMPAT_PATH: compat,
        control.RELEASE_BASIS: foundation,
        NOTES_PATH: notes,
    }
    archive = package(files)
    fmt = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = canonical_json({
        "v": 1, "channel": "stable", "sequence": sequence, "version": version, "build_id": build_id,
        "published_at": fmt(now - timedelta(minutes=1)), "expires_at": fmt(now + timedelta(minutes=30)),
        "os": "linux", "arch": "amd64", "updater_protocol": 1, "schema": OLD.schema,
        "worker_protocol": OLD.worker_protocol, "archive_size": len(archive), "archive_sha256": sha(archive),
        "files": {path: sha(data) for path, data in files.items()},
    })
    sig = signer.sign(raw)
    feed = gh.encode_feed(raw, sig, compat, foundation, notes)
    return SimpleNamespace(raw=raw, sig=sig, compat=compat, foundation=foundation, notes=notes, feed=feed,
                           archive=archive, url=f"{ASSET_BASE}/v{version}/{sha(archive)}.tar",
                           manifest=authenticate(raw, sig, signer.public_key().public_bytes_raw(), now=now))


def http(body=b"", *, status=200, headers=(), length=None):
    if length is None:
        length = len(body)
    head = [("Content-Length", str(length)), *headers]
    return (f"HTTP/1.1 {status} Synthetic\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in head) + "\r\n").encode("ascii") + body


class Opener:
    def __init__(self):
        self.responses, self.calls, self.per_reader = {}, [], local()

    def open(self, request, *, timeout):
        url = request.full_url
        assert timeout == 12 and request.get_method() == "GET"
        headers = {k.lower(): v for k, v in request.header_items()}
        assert headers == {"accept-encoding": "identity", "cache-control": "no-cache"}
        self.calls.append(url)
        raw = getattr(self.per_reader, "responses", self.responses)[url]
        response = Response(url, raw)
        try:
            response.begin()
        except BaseException:
            response.close()
            raise
        if response.status != 200:
            raise HTTPError(url, response.status, "synthetic", response.headers, response)
        return response


@pytest.fixture
def fixture(monkeypatch):
    opener = Opener()

    def create(*handlers):
        assert handlers[0].proxies == {}
        response = object()
        assert handlers[2].https_response(None, response) is response
        return opener

    monkeypatch.setattr(gh, "build_opener", create)
    clock = SimpleNamespace(elapsed=100, now=NOW)
    monkeypatch.setattr(gh, "monotonic", lambda: clock.elapsed)
    client = gh.GitHubSource(public_key=PUBLIC, now=lambda: clock.now)
    return SimpleNamespace(client=client, opener=opener, clock=clock)


def new_controller(fixture, *, installed=OLD, host=None):
    journal = []
    host = host or SimpleNamespace(status=lambda: State("offline", installed, None, installed.sequence, None))
    ctrl = control.ReleaseController(
        supervisor=host, source=fixture.client, key=PUBLIC, platform=("linux", "amd64"),
        ready=lambda: True, inventory=lambda: control.Inventory(FOUNDATION, (), ()),
        validate_slot=lambda *args: pytest.fail("unexpected admission"),
        validate_boot=lambda *args: pytest.fail("unexpected preflight"),
        journal=SimpleNamespace(read=lambda: None, write=journal.append), now=lambda: NOW,
    )
    return ctrl, journal


def test_feed_codec_keeps_exact_bytes_and_fixed_ref():
    item = signed()
    assert gh.FEED_URL == (
        "https://raw.githubusercontent.com/Frankly666/pivot-agent-console/"
        "refs/heads/release-channel/stable/feed.json")
    assert gh.decode_feed(item.feed) == gh.FeedEnvelope(
        item.raw, item.sig, item.compat, item.foundation, item.notes)
    assert not item.feed.endswith(b"\n") and gh.encode_feed(
        item.raw, item.sig, item.compat, item.foundation, item.notes) == item.feed
    with pytest.raises(UpdateError):
        gh.encode_feed(item.raw, item.sig, item.compat, item.foundation, b"x" * (gh.MAX_NOTES + 1))
    with pytest.raises(UpdateError):
        gh.GitHubSource(public_key=b"", now=lambda: NOW)


@pytest.mark.parametrize("fault", [
    "duplicate", "extra", "missing", "boolean-version", "future-version", "wrong-type",
    "invalid-b64", "bad-pad-bits", "short-signature", "empty", "whitespace", "oversized",
])
def test_feed_rejects_noncanonical_or_unbounded_data(fault):
    raw = signed().feed
    doc = json.loads(raw)
    if fault == "duplicate":
        altered = raw[:-1] + b',"v":1}'
    elif fault == "whitespace":
        altered = raw + b"\n"
    elif fault == "oversized":
        altered = b" " * (gh.MAX_FEED + 1)
    else:
        if fault == "missing":
            doc.pop("foundation_b64")
        elif fault == "extra":
            doc["url"] = "https://example.invalid/other"
        elif fault == "boolean-version":
            doc["v"] = True
        elif fault == "future-version":
            doc["v"] = 2
        elif fault == "wrong-type":
            doc["notes_b64"] = []
        elif fault == "invalid-b64":
            doc["notes_b64"] = "-_=="
        elif fault == "bad-pad-bits":
            doc["notes_b64"] = "AB=="
        elif fault == "short-signature":
            doc["signature_b64"] = "AA=="
        elif fault == "empty":
            doc["compatibility_b64"] = ""
        altered = canonical_json(doc)
    with pytest.raises(UpdateError):
        gh.decode_feed(altered)


def test_refresh_uses_one_fixed_get_with_no_archive_or_live_operation(fixture):
    item = signed()
    fixture.opener.responses[gh.FEED_URL] = http(item.feed)
    ctrl, journal = new_controller(fixture)
    ctrl.refresh()
    preview = ctrl.check("fixture")
    assert preview["state"] == "available" and preview["confirmation"]
    assert preview["notes"]["features"] == ("合成验证 b",)
    assert fixture.opener.calls == [gh.FEED_URL] and not journal


@pytest.mark.parametrize("fault", ["foreign-key", "cross-generation", "expired"])
def test_untrusted_feed_clears_snapshot_and_does_not_fetch_archive(fixture, fault):
    item, newer = signed(), signed("c", 3)
    fixture.opener.responses[gh.FEED_URL] = http(item.feed)
    fixture.client.read_manifest()
    assert fixture.client.read_compatibility(sha(item.compat)) == item.compat
    if fault == "foreign-key":
        invalid = signed(signer=Ed25519PrivateKey.from_private_bytes(bytes(reversed(range(1, 33))))).feed
    elif fault == "cross-generation":
        invalid = gh.encode_feed(newer.raw, item.sig, newer.compat, newer.foundation, newer.notes)
    else:
        invalid = signed(now=NOW - timedelta(days=1)).feed
    fixture.opener.responses[gh.FEED_URL] = http(invalid)
    with pytest.raises(UpdateError):
        fixture.client.read_manifest()
    with pytest.raises(UpdateError):
        fixture.client.read_compatibility(sha(item.compat))
    with pytest.raises(UpdateError):
        fixture.client.read_notes(sha(item.notes))
    assert fixture.opener.calls == [gh.FEED_URL] * 2


def test_signed_older_release_does_not_offer_a_confirmation(fixture):
    old, installed = signed(), signed("c", 3).manifest.release
    fixture.opener.responses[gh.FEED_URL] = http(old.feed)
    ctrl, journal = new_controller(fixture, installed=installed)
    ctrl.refresh()
    preview = ctrl.check("fixture")
    assert preview["state"] == "blocked" and preview["confirmation"] is None
    assert "release_identity_conflict" in {item["code"] for item in preview["findings"]}
    assert fixture.opener.calls == [gh.FEED_URL] and not journal


@pytest.mark.parametrize("kind", ["compatible", "foundation", "notes"])
def test_snapshot_metadata_must_match_the_signed_digest_and_role(fixture, kind):
    item = signed()
    blobs = [item.compat, item.foundation, item.notes]
    idx = {"compatible": 0, "foundation": 1, "notes": 2}[kind]
    original = blobs[idx]
    blobs[idx] = b"tampered"
    fixture.opener.responses[gh.FEED_URL] = http(gh.encode_feed(item.raw, item.sig, *blobs))
    fixture.client.read_manifest()
    loader = fixture.client.read_notes if idx == 2 else fixture.client.read_compatibility
    for value in (sha(original), sha(b"tampered"), "x"):
        with pytest.raises(UpdateError):
            loader(value)
    with pytest.raises(UpdateError):
        fixture.client.read_notes(sha(item.compat))
    assert fixture.opener.calls == [gh.FEED_URL]


def test_snapshot_isolated_between_simultaneous_readers(fixture):
    a, b = signed(), signed("c", 3)
    meet = Barrier(2, timeout=3)

    def read(own, other):
        fixture.opener.per_reader.responses = {gh.FEED_URL: http(own.feed)}
        assert fixture.client.read_manifest() == (own.raw, own.sig)
        meet.wait()
        assert fixture.client.read_compatibility(sha(own.compat)) == own.compat
        assert fixture.client.read_compatibility(sha(own.foundation)) == own.foundation
        assert fixture.client.read_notes(sha(own.notes)) == own.notes
        with pytest.raises(UpdateError):
            fixture.client.read_notes(sha(other.notes))

    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = (workers.submit(read, a, b), workers.submit(read, b, a))
        for result in pending:
            result.result(timeout=5)
    with pytest.raises(UpdateError):
        fixture.client.read_notes(sha(a.notes))
    assert fixture.opener.calls == [gh.FEED_URL] * 2


@pytest.mark.parametrize("raw", [
    http(status=302, headers=(("Location", CDN_URL),)),
    http(b"", headers=(("Content-Encoding", "gzip"),)),
    http(b"short", length=1024),
    http(b"", length=gh.MAX_FEED + 1),
    b"invalid head\r\n\r\n",
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n8\r\nabc",
])
def test_raw_never_follows_redirects_or_accepts_bad_framing(fixture, raw):
    fixture.opener.responses[gh.FEED_URL] = raw
    with pytest.raises(UpdateError):
        fixture.client.read_manifest()
    assert fixture.opener.calls == [gh.FEED_URL]


@pytest.mark.parametrize("redirect", [False, True])
def test_asset_uses_exact_version_and_signed_digest_then_keeps_original_archive_checks(fixture, tmp_path, redirect):
    item = signed()
    fixture.opener.responses = {item.url: http(item.archive)}
    expected = [item.url]
    if redirect:
        fixture.opener.responses = {item.url: http(status=302, headers=(("Location", CDN_URL),)),
                                    CDN_URL: http(item.archive)}
        expected.append(CDN_URL)
    archive_path, payload = tmp_path / "artifact", tmp_path / "payload"
    with fixture.client.open_archive(item.manifest) as archive:
        artifact.stage_archive(archive, item.manifest, archive_path, payload)
    assert archive_path.read_bytes() == item.archive and payload.joinpath("pivot_app/main.py").is_file()
    assert fixture.opener.calls == expected


@pytest.mark.parametrize("locations", [
    (),
    (CDN_URL, CDN_URL),
    (CDN_URL.replace("https:", "http:"),),
    (CDN_URL.replace("com/", "com:443/"),),
    (CDN_URL.replace("https://", "https://u@"),),
    (CDN_URL + "#fragment",),
    (CDN_URL.replace("1487027785", "01487027785"),),
    (CDN_URL.replace("1487027785", "unrelated"),),
    (CDN_URL.replace("release-assets.githubusercontent.com", "objects.githubusercontent.com"),),
    (CDN_URL.replace("release-assets.githubusercontent.com", "release-assets.githubusercontent.com.invalid"),),
    (CDN_URL.removeprefix("https:"),),
    (CDN_URL.replace("github-production-release-asset/", "other/"),),
])
def test_asset_redirect_rejects_nonexact_origin_or_repository(fixture, locations):
    item = signed()
    fixture.opener.responses[item.url] = http(status=302, headers=tuple(("Location", v) for v in locations))
    with pytest.raises(UpdateError, match="redirect refused"):
        with fixture.client.open_archive(item.manifest):
            pytest.fail("unexpected acceptance")
    assert fixture.opener.calls == [item.url]


def test_asset_refuses_a_second_redirect_and_never_uses_unsigned_url_values(fixture):
    item = signed()
    fixture.opener.responses = {item.url: http(status=302, headers=(("Location", CDN_URL),)),
                                CDN_URL: http(status=302, headers=(("Location", CDN_URL),))}
    with pytest.raises(UpdateError):
        with fixture.client.open_archive(item.manifest):
            pytest.fail("unexpected acceptance")
    for malformed in (replace(item.manifest, archive_sha256="wrong"),
                      replace(item.manifest, release=replace(item.manifest.release, version="v1.1.0")),
                      replace(item.manifest, archive_size=True)):
        with pytest.raises(UpdateError):
            with fixture.client.open_archive(malformed):
                pytest.fail("unexpected acceptance")
    assert fixture.opener.calls == [item.url, CDN_URL]


@pytest.mark.parametrize(("status", "retry_after", "seconds"), [
    (403, "600", 600),
    (429, format_datetime(NOW + timedelta(seconds=480), usegmt=True), 480),
    (429, "bad", 60),
    (403, None, 60),
])
def test_rate_limit_blocks_other_thread_and_asset_until_deadline(fixture, status, retry_after, seconds):
    item = signed()
    fixture.opener.responses = {gh.FEED_URL: http(item.feed), item.url: http(item.archive)}
    fixture.client.read_manifest()
    headers = (("Retry-After", retry_after),) if retry_after is not None else ()
    fixture.opener.responses[gh.FEED_URL] = http(status=status, headers=headers)
    with pytest.raises(UpdateError, match="temporarily"):
        fixture.client.read_manifest()
    with pytest.raises(UpdateError):
        fixture.client.read_notes(sha(item.notes))
    fixture.opener.responses[gh.FEED_URL] = http(item.feed)
    fixture.clock.elapsed += seconds - 1

    def try_asset():
        with pytest.raises(UpdateError, match="temporarily"):
            with fixture.client.open_archive(item.manifest):
                pytest.fail("asset request during cooldown")

    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(try_asset).result(timeout=3)
    assert fixture.opener.calls == [gh.FEED_URL] * 2
    fixture.clock.elapsed += 1
    assert fixture.client.read_manifest() == (item.raw, item.sig)
    assert fixture.opener.calls == [gh.FEED_URL] * 3



def test_confirmation_requires_a_fresh_trusted_feed_before_archive(fixture, monkeypatch):
    old, new = signed(), signed("c", 3)
    fixture.opener.responses[gh.FEED_URL] = http(old.feed)
    calls = []
    host = SimpleNamespace(status=lambda: State("offline", OLD, None, 1, None),
                           apply=lambda *args, **kwargs: calls.append("applied"))
    ctrl, journal = new_controller(fixture, host=host)
    ctrl.refresh()
    nonce = ctrl.check("fixture")["confirmation"]
    assert nonce
    cross_generation = gh.encode_feed(new.raw, old.sig, new.compat, new.foundation, new.notes)
    fixture.opener.responses[gh.FEED_URL] = http(cross_generation)
    immediate_update(monkeypatch)
    result = ctrl.confirm(nonce, "fixture")["operation"]
    assert (result["phase"], result["reason"]) == ("failed", "release_recheck_failed")
    assert fixture.opener.calls == [gh.FEED_URL] * 2 and not calls
    assert all(row.phase != "download" for row in journal)
    assert ctrl.read()["state"] == "unchecked" and ctrl.candidate is None
    with pytest.raises(UpdateError, match="stale"):
        ctrl.confirm(nonce, "fixture")

@pytest.mark.parametrize("bad", [
    http(b"wrong", length=5),
    http(b"", headers=(("Content-Encoding", "gzip"),)),
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n8\r\nabc",
    http(status=429, headers=(("Retry-After", "60"),)),
])
def test_failed_cdn_download_never_drains_previous_build(fixture, tmp_path, monkeypatch, bad):
    item = signed()
    fixture.opener.responses = {gh.FEED_URL: http(item.feed),
                                item.url: http(status=302, headers=(("Location", CDN_URL),)), CDN_URL: bad}
    root = tmp_path / "releases-test"
    root.mkdir(mode=0o700)
    (root / "releases").mkdir(mode=0o700)
    (root / "releases" / OLD.build_id).mkdir(mode=0o700)
    (root / "current").symlink_to(f"releases/{OLD.build_id}")
    (root / "lock").touch(mode=0o600)
    state = root / "state.json"
    before = canonical_json(asdict(State("offline", OLD, None, 1, None)))
    state.write_bytes(before)
    state.chmod(0o600)
    changes = []

    def mutate(*args):
        changes.append(args)
        raise AssertionError("modified the running service")

    host = SimpleNamespace(
        read=lambda release: Health(release.build_id, "old-boot", release.schema, True, True, True),
        quiesce=mutate, stop=mutate, start_maintenance=mutate, activate=mutate, restore=mutate,
    )
    manager = ReleaseSupervisor(root, install_id="offline", public_key=PUBLIC, host_os="linux", arch="amd64",
                                source=fixture.client, adapter=host, now=lambda: NOW)
    ctrl, journal = new_controller(fixture, host=manager)
    ctrl.refresh()
    nonce = ctrl.check("fixture")["confirmation"]
    assert nonce
    immediate_update(monkeypatch)
    op = ctrl.confirm(nonce, "fixture")["operation"]
    assert (op["phase"], op["reason"]) == ("failed", "release_verification_failed")
    assert fixture.opener.calls == [gh.FEED_URL, gh.FEED_URL, item.url, CDN_URL]
    assert os.readlink(root / "current") == f"releases/{OLD.build_id}" and state.read_bytes() == before
    assert [p.name for p in (root / "releases").iterdir()] == [OLD.build_id] and not changes
    assert any(row.phase == "download" and row.signed_total_bytes == item.manifest.archive_size for row in journal)
    if b" 429 " in bad:
        before_requests = tuple(fixture.opener.calls)
        with pytest.raises(UpdateError, match="temporarily"):
            fixture.client.read_manifest()
        assert tuple(fixture.opener.calls) == before_requests


@pytest.mark.parametrize("trusted_clock", ["expired", "naive"])
def test_snapshot_and_archive_require_current_signature_interval(fixture, trusted_clock):
    item = signed()
    fixture.opener.responses = {gh.FEED_URL: http(item.feed), item.url: http(item.archive)}
    fixture.client.read_manifest()
    assert fixture.client.read_notes(sha(item.notes)) == item.notes
    fixture.clock.now = item.manifest.expires_at if trusted_clock == "expired" else NOW.replace(tzinfo=None)
    for callback, value in ((fixture.client.read_notes, item.notes),
                            (fixture.client.read_compatibility, item.foundation)):
        with pytest.raises(UpdateError, match="expired or clock untrusted"):
            callback(sha(value))
    with pytest.raises(UpdateError, match="expired or clock untrusted"):
        with fixture.client.open_archive(item.manifest):
            pytest.fail("stale manifest exposed archive")
    assert fixture.opener.calls == [gh.FEED_URL]


@pytest.mark.parametrize("point", ["first-response", "cdn-response", "body"])
def test_download_cannot_cross_expiry_to_next_step(fixture, monkeypatch, point):
    item = signed()
    fixture.opener.responses = {item.url: http(status=302, headers=(("Location", CDN_URL),)),
                                CDN_URL: http(item.archive)}
    previous = fixture.opener.open

    def advance(request, *, timeout):
        try:
            return previous(request, timeout=timeout)
        finally:
            if (point, request.full_url) in (("first-response", item.url), ("cdn-response", CDN_URL)):
                fixture.clock.now = item.manifest.expires_at

    monkeypatch.setattr(fixture.opener, "open", advance)
    with pytest.raises(UpdateError, match="expired or clock untrusted"):
        with fixture.client.open_archive(item.manifest) as response:
            assert point == "body"
            assert response.read() == item.archive
            fixture.clock.now = item.manifest.expires_at
    assert fixture.opener.calls == ([item.url] if point == "first-response" else [item.url, CDN_URL])


@pytest.fixture
def stdlib_transport(monkeypatch):
    # Keep the stdlib status/redirect chain. Only replace its socket-backed HTTPS handler.
    from email.message import Message
    import socket
    from urllib.response import addinfourl

    responses, calls = {}, []

    class MemoryHTTPS(gh.HTTPSHandler):
        def https_open(self, request):
            url = request.full_url
            calls.append(url)
            code, headers, body = responses[url]
            message = Message()
            for name, value in headers:
                message.add_header(name, value)
            response = addinfourl(BytesIO(body), message, url, code=code)
            response.msg = "synthetic"
            return response

    actual_builder = gh.build_opener

    def build(proxy, tls, handler):
        return actual_builder(proxy, MemoryHTTPS(context=tls._context), handler)

    monkeypatch.setattr(gh, "build_opener", build)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: pytest.fail("no socket allowed"))
    return gh.GitHubSource(public_key=PUBLIC, now=lambda: NOW), responses, calls


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_stdlib_raw_status_never_parses_malformed_location(stdlib_transport, status):
    client, responses, calls = stdlib_transport
    responses[gh.FEED_URL] = (status, (("Location", "https://[invalid/?sig=fixture-marker"),), b"")
    with pytest.raises(UpdateError, match="^unexpected GitHub release response$") as error:
        client.read_manifest()
    assert "fixture-marker" not in str(error.value) and calls == [gh.FEED_URL]


def test_stdlib_asset_redirect_validation_is_the_only_parser(stdlib_transport):
    client, responses, calls = stdlib_transport
    item = signed()
    responses[item.url] = (302, (("Location", "https://[invalid/?sig=fixture-marker"),), b"")
    with pytest.raises(UpdateError, match="^GitHub release asset redirect refused$") as error:
        with client.open_archive(item.manifest):
            pytest.fail("malformed redirect exposed archive")
    assert "fixture-marker" not in str(error.value) and calls == [item.url]
    responses[item.url] = (302, (("Location", CDN_URL),), b"")
    responses[CDN_URL] = (200, (("Content-Length", str(len(item.archive))),), item.archive)
    with client.open_archive(item.manifest) as response:
        assert response.read() == item.archive
    assert calls == [item.url, item.url, CDN_URL]


def test_tls_ignores_environment_keylog_but_verifies_system_roots(monkeypatch, tmp_path):
    import ssl

    keylog = tmp_path / "fixture-only-keylog"
    monkeypatch.setenv("SSLKEYLOGFILE", str(keylog))
    contexts = []

    def build(proxy, tls, status_handler):
        contexts.append(tls._context)
        return object()

    monkeypatch.setattr(gh, "build_opener", build)
    gh.GitHubSource(public_key=PUBLIC, now=lambda: NOW)
    context, = contexts
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert context.keylog_filename is None and not keylog.exists()


@pytest.mark.parametrize(("has_file", "has_dir"), [
    (True, True), (True, False), (False, True), (False, False),
], ids=["bundle-and-directory", "bundle-only", "directory-only", "no-compiled-roots"])
def test_tls_uses_only_compiled_openssl_paths(monkeypatch, tmp_path, has_file, has_dir):
    approved_file, approved_dir = tmp_path / "compiled.pem", tmp_path / "compiled-certs"
    ambient_file, ambient_dir = tmp_path / "ambient.pem", tmp_path / "ambient-certs"
    ambient_file.touch()
    ambient_dir.mkdir()
    monkeypatch.setenv("SSL_CERT_FILE", str(ambient_file))
    monkeypatch.setenv("SSL_CERT_DIR", str(ambient_dir))
    if has_file:
        approved_file.touch()
    if has_dir:
        approved_dir.mkdir()
    monkeypatch.setattr(gh.ssl, "get_default_verify_paths", lambda: SimpleNamespace(
        openssl_cafile=str(approved_file), openssl_capath=str(approved_dir),
        cafile=os.environ["SSL_CERT_FILE"], capath=os.environ["SSL_CERT_DIR"],
    ))
    loaded, openers = [], []

    def context(protocol):
        assert protocol == gh.ssl.PROTOCOL_TLS_CLIENT
        return SimpleNamespace(
            load_default_certs=lambda purpose: loaded.append(("ambient", "ambient")),
            load_verify_locations=lambda *, cafile, capath: loaded.append((cafile, capath)),
        )

    monkeypatch.setattr(gh.ssl, "SSLContext", context)
    monkeypatch.setattr(gh, "build_opener", lambda *handlers: openers.append(handlers))
    if not (has_file or has_dir):
        with pytest.raises(UpdateError, match="^approved system CA store unavailable$"):
            gh.GitHubSource(public_key=PUBLIC, now=lambda: NOW)
        assert loaded == openers == []
    else:
        gh.GitHubSource(public_key=PUBLIC, now=lambda: NOW)
        assert loaded == [(str(approved_file) if has_file else None, str(approved_dir) if has_dir else None)]
        assert len(openers) == 1


def test_tls_invalid_compiled_bundle_fails_closed(monkeypatch, tmp_path):
    invalid = tmp_path / "invalid-ca.pem"
    invalid.write_text("not a certificate\n")
    monkeypatch.setattr(gh.ssl, "get_default_verify_paths", lambda: SimpleNamespace(
        openssl_cafile=str(invalid), openssl_capath=None))
    monkeypatch.setattr(gh, "build_opener", lambda *handlers: pytest.fail("opened untrusted transport"))
    with pytest.raises(UpdateError, match="^approved system CA store unavailable$"):
        gh.GitHubSource(public_key=PUBLIC, now=lambda: NOW)
