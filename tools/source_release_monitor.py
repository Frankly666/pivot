"""Discover a source release; never download, switch, or install it.

Production discovery reads only ``/releases/latest``. A test instance may be
explicitly bound to the prerelease listing of the same pinned repository; that
channel is opt-in and never changes the production default.
"""

import http.client
import json
import os
import re
import subprocess
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import stage_release as transport
from .check_release_publication import REPO, REPO_ID, Mismatch, invalid_constant, unique_object

INTERVAL = 300
_SHA = re.compile(r"[0-9a-f]{40}")
_API = f"/repos/{REPO}"
_API_TIMEOUT = 5
_API_BUDGET = 12
_MAX_RESPONSE = 512 * 1024

# Explicit, test-instance-only channel binding. The only non-default value is
# an exact literal; no URL, repository, tag or route can be supplied here.
CHANNEL_ENV = "PIVOT_SOURCE_CHANNEL"
STABLE, TEST = "stable", "test"
_TEST_LISTING = "/releases?per_page=100"
_MAX_LISTING = 100


def source_channel():
    """The channel bound to this process by the trusted launcher.

    ``stable`` is the unconditional default: /releases/latest never returns a
    prerelease on GitHub, so a prerelease can never reach the stable entrance.
    Only the exact ``test`` literal selects the same-repo prerelease listing.
    """
    value = os.environ.get(CHANNEL_ENV, STABLE)
    if value not in (STABLE, TEST):
        raise Mismatch("Invalid source release channel")
    return value


def bind_source_channel(channel):
    """Called only once, by the trusted launcher, before any child is forked."""
    if type(channel) is not str or channel not in (STABLE, TEST):
        raise Mismatch("Invalid source release channel")
    os.environ[CHANNEL_ENV] = channel


def _fetch(path):
    """One bounded same-host request. Only routes chosen by this module are used."""
    from . import github_read_credential as credential

    deadline = time.monotonic() + _API_BUDGET
    with closing(http.client.HTTPSConnection(credential.API_HOST, timeout=_API_TIMEOUT)) as conn:
        headers = {"User-Agent": "Pivot-source-discovery", "Accept": "application/vnd.github+json",
                   "Accept-Encoding": "identity", "X-GitHub-Api-Version": "2022-11-28"}
        conn.request("GET", _API + path, headers=credential.api_headers(headers, credential.API_HOST))
        with conn.getresponse() as stream:
            # Any error (including unauthorized/insufficient/rate-limited) is a
            # failure below, never a "no update" or "current" result.
            data = bytearray()
            for chunk in transport.chunks(stream, _MAX_RESPONSE):
                if time.monotonic() >= deadline:
                    raise Mismatch("Source release metadata timed out")
                data.extend(chunk)
    return json.loads(data, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def _read(path):
    # Recheck the optional deployment-owned credential on every discovery.
    from . import github_read_credential as credential

    credential.reload()
    doc = _fetch(path)
    if type(doc) is not dict:
        raise Mismatch("Expected source release metadata")
    return doc


def _read_listing(path):
    """The test listing is the only route that may return a JSON array."""
    from . import github_read_credential as credential

    credential.reload()
    return _fetch(path)


def _version(tag):
    if type(tag) is not str or not tag.startswith("v"):
        raise Mismatch("Invalid source tag")
    return transport.version(tag[1:])


def _sha(value):
    if type(value) is not str or _SHA.fullmatch(value) is None:
        raise Mismatch("Invalid source object ID")
    return value


def _object_sha(obj, kind):
    if type(obj) is not dict or obj.get("type") != kind:
        raise Mismatch("Unexpected source object type")
    return _sha(obj.get("sha"))


def _published(value):
    if type(value) is not str or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value) is None:
        raise Mismatch("Missing publication time")
    published = datetime.fromisoformat(value[:-1] + "+00:00")
    if published > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise Mismatch("Publication time is in the future")


def _stable_release():
    """The one production entrance. GitHub excludes prereleases and drafts."""
    return _read("/releases/latest")


def _test_release():
    """Select the highest-version published prerelease from the same-repo listing.

    Only this opt-in path reads /releases. The same-repo listing also carries
    stable releases and, for an authorized caller, drafts; those are not test
    candidates and are ignored without reading their tag, URL or publication
    time. Every remaining entry is screened before the highest ``vX.Y.Z`` wins;
    there is no caller-supplied tag, id, URL or cross-repository field in the
    selection.
    """
    listing = _read_listing(_TEST_LISTING)
    if type(listing) is not list or not 1 <= len(listing) <= _MAX_LISTING:
        raise Mismatch("Invalid source prerelease listing")
    best = None
    for release in listing:
        if type(release) is not dict:
            raise Mismatch("Invalid source prerelease entry")
        if release.get("prerelease") is False or release.get("draft") is True:
            # A stable release or a draft can never win the test selection.
            continue
        tag = release.get("tag_name")
        _version(tag)
        if (
            release.get("draft") is not False or release.get("prerelease") is not True
            or release.get("immutable") is not True
            or release.get("html_url") != f"https://github.com/{REPO}/releases/tag/{tag}"
        ):
            raise Mismatch("Not a published immutable source prerelease")
        _published(release.get("published_at"))
        if best is None or _version(tag) > _version(best["tag_name"]):
            best = release
    if best is None:
        raise Mismatch("No published immutable source prerelease")
    return best


def _release_record():
    """Read release identity and the annotation from one pinned tag object.

    First install and web updates share this path: the original repository's
    published, immutable, non-prerelease GitHub Release. A branch, plain tag,
    draft, prerelease or demo is never a stable source.
    """
    repo = _read("")
    if (
        type(repo.get("id")) is not int or repo["id"] != REPO_ID or repo.get("full_name") != REPO
        or repo.get("private") is not False or repo.get("archived") is not False
        or repo.get("visibility") != "public"
    ):
        raise Mismatch("Source repository identity differs")

    channel = source_channel()
    release = _test_release() if channel == TEST else _stable_release()
    tag = release.get("tag_name")
    _version(tag)
    if (
        release.get("draft") is not False
        or release.get("prerelease") is not (channel == TEST)
        or release.get("immutable") is not True
        or release.get("html_url") != f"https://github.com/{REPO}/releases/tag/{tag}"
    ):
        raise Mismatch("Not a published immutable source release")
    _published(release.get("published_at"))
    if channel == TEST:
        exact = _read("/releases/tags/" + tag)
        identity = ("tag_name", "draft", "prerelease", "immutable", "html_url", "published_at")
        if any(exact.get(field) != release.get(field) for field in identity):
            raise Mismatch("Source prerelease identity differs")

    refname = f"refs/tags/{tag}"
    ref = _read(f"/git/ref/tags/{tag}")
    if ref.get("ref") != refname:
        raise Mismatch("Resolved a different source ref")
    tag_sha = _object_sha(ref.get("object"), "tag")
    annotated = _read("/git/tags/" + tag_sha)
    if _sha(annotated.get("sha")) != tag_sha or annotated.get("tag") != tag:
        raise Mismatch("Annotated source tag differs")
    return tag, _object_sha(annotated.get("object"), "commit"), annotated.get("message")


def latest_source_release():
    """Discover the bound channel's tag and commit. This alone never authorizes a switch."""
    return _release_record()[:2]


def _details(record):
    # Release descriptions can be edited. Only show and bind the annotation of
    # the immutable release's tag, not a mutable body or a semver-based guess.
    tag, commit, message = record
    if type(message) is not str:
        raise Mismatch("No update declaration")
    heading, _, notes = message.replace("\r\n", "\n").partition("\n")
    risk = {"Pivot-Update: non_breaking": "non_breaking",
            "Pivot-Update: breaking_reversible": "breaking_reversible"}.get(heading)
    notes = notes.rstrip("\n")
    if (not risk or not notes.strip() or len(notes) > 4096
            or any(line.lstrip().startswith("Pivot-Update:") for line in notes.splitlines())
            or re.search(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", notes)):
        raise Mismatch("Invalid update declaration")
    return tag, commit, notes, risk


def latest_source_details():
    """Resolve the exact tag, commit, notes and risk again before submitting."""
    return _details(_release_record())


def _git(checkout, *args):
    return subprocess.run(
        ["git", "-C", str(checkout), *args], check=True, capture_output=True, text=True, timeout=5,
        env={"PATH": os.defpath, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_CONFIG_GLOBAL": os.devnull,
             "GIT_CONFIG_SYSTEM": os.devnull, "GIT_TERMINAL_PROMPT": "0"},
    ).stdout.strip()


class SourceReleaseMonitor:
    """Opt-in monitor for a verified source checkout; one poller per Web process."""

    def __init__(self, *, checkout, installed_tag, installed_commit):
        self._checkout = Path(checkout)
        _version(installed_tag)
        _sha(installed_commit)
        # The first-install controller launched this service with the caller's
        # explicitly read tag/commit and a bound channel. There is no committed
        # pin to compare against: the checkout's annotated tag and the channel
        # binding below are the identity of the installed source.
        source_channel()
        self._installed = self._highest = (installed_tag, installed_commit)
        self._seen = {installed_commit}
        self._lock = threading.Lock()
        self._state = ("disabled", None, 0)
        self._running = False

    def _bind(self, main_file):
        root = self._checkout
        installed_tag, installed_commit = self._installed
        ref = "refs/tags/" + installed_tag
        expected_main = root / "pivot_app" / "main.py"
        if (
            not root.is_absolute() or root.resolve(strict=True) != root
            or Path(main_file).absolute() != expected_main
            or expected_main.resolve(strict=True) != expected_main or not expected_main.is_file()
            or Path(_git(root, "rev-parse", "--show-toplevel")) != root
            or _git(root, "rev-parse", "--verify", "HEAD^{commit}") != installed_commit
            or _git(root, "cat-file", "-t", ref) != "tag"
            or _git(root, "rev-parse", "--verify", ref + "^{commit}") != installed_commit
            or _git(root, "hash-object", "--no-filters", "--", str(expected_main))
                != _git(root, "rev-parse", "--verify", installed_commit + ":pivot_app/main.py")
        ):
            raise Mismatch("Running source entry point differs from the installed identity")

    def _poll(self, stop):
        while not stop.is_set():
            try:
                record = _release_record()
                target = record[:2]
                with self._lock:
                    if stop.is_set():
                        return
                    if target != self._highest:
                        if _version(target[0]) <= _version(self._highest[0]) or target[1] in self._seen:
                            raise Mismatch("Source version rollback or identity changed")
                        self._highest = target
                        self._seen.add(target[1])
                    state = "current" if target == self._installed else "available"
                    self._state = (state, record, time.monotonic() + INTERVAL)
            except Exception:
                # Keep serving the current build; never expose transport details or stale candidates.
                with self._lock:
                    if stop.is_set():
                        return
                    self._state = ("unavailable", None, 0)
            stop.wait(INTERVAL)

    def _active_state(self):
        with self._lock:
            state, release, deadline = self._state
        if deadline and time.monotonic() >= deadline:
            return "unavailable", None
        return state, release

    def snapshot(self):
        state, release = self._active_state()
        if release is None:
            return {"state": state}
        return {"state": state, "version": release[0][1:]}

    def candidate(self):
        """The cached tag and commit, not permission to apply. Revalidate on confirmation."""
        state, release = self._active_state()
        return release[:2] if state == "available" else None

    @property
    def installed(self):
        return self._installed

    def candidate_details(self, *, fresh=False):
        state, record = self._active_state()
        if state != "available":
            return None
        details = _details(record)
        if fresh:
            self._bind(self._checkout / "pivot_app/main.py")
            if latest_source_details() != details or self._active_state() != (state, record):
                return None
        return details

    @contextmanager
    def running(self, main_file):
        try:
            self._bind(main_file)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            yield
            return

        with self._lock:
            started = not self._running
            if started:
                self._running = True
                self._state = ("checking", None, time.monotonic() + INTERVAL)
        if not started:
            yield
            return

        stop = threading.Event()
        worker = threading.Thread(target=self._poll, args=(stop,), name="pivot-source-release-check", daemon=True)
        worker.start()
        try:
            yield
        finally:
            with self._lock:
                stop.set()
                self._running = False
                self._state = ("disabled", None, 0)
