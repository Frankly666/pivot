"""Cold admission of a fixed repository; no network, no real service or signing key."""
from dataclasses import replace
from hashlib import sha256
import os
import stat
import sys
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import pytest

from deploy.prepare_github_update_profile import main, prepare
from pivot_release_update.artifact import HttpsSource
from pivot_release_update.managed import _decode_profile, app_slot, approved_profile, release_source
from pivot_release_update.manifest import UpdateError, canonical_json


@pytest.fixture
def draft(tmp_path):
    host = dict(installation="a" * 32, app_base=str(tmp_path / "base"), release_root=str(tmp_path / "updates"),
                controller_uid=7721, app_uid=7722, sharing_gid=7723, public_origin="http://work.example.org",
                base_digest="c" * 64, db_description=str(tmp_path / "private" / "db.json"))
    (tmp_path / "base").mkdir()
    (tmp_path / "updates").mkdir()
    signing_key = Ed25519PrivateKey.generate()
    public = signing_key.public_key()
    pem = public.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    key_file = tmp_path / "key.pem"
    host_file = tmp_path / "host.json"
    key_file.write_bytes(pem)
    host_file.write_bytes(canonical_json(host))
    return SimpleNamespace(host=host, host_file=host_file, key_file=key_file,
                           output=tmp_path / "new.json", key=public.public_bytes_raw(),
                           profile=dict(host, v=2, source="github-official-v1", raw_key=public.public_bytes_raw().hex()),
                           digest=sha256(pem).hexdigest(), signing_key=signing_key)


def test_cli_only_prepares_an_untrusted_draft(draft, capsys):
    args = ["--host", str(draft.host_file), "--public-key", str(draft.key_file),
            "--public-key-sha256", draft.digest, "--output", str(draft.output)]
    assert main(args) == 0
    raw = draft.output.read_bytes()
    assert raw == canonical_json(draft.profile)
    assert stat.S_IMODE(draft.output.stat().st_mode) == 0o600
    assert capsys.readouterr().out.strip() == sha256(raw).hexdigest()
    # A draft is never a service authorization (temporary/non-admin path).
    with pytest.raises(UpdateError):
        approved_profile(draft.output, sha256(raw).hexdigest())
    assert main(args) == 1 and draft.output.read_bytes() == raw
    err = capsys.readouterr().err
    assert err and draft.digest not in err and str(draft.host_file) not in err


def test_legacy_profile_never_migrated_or_used_as_fallback(draft):
    old = dict(draft.host, v=1, stable_origin="https://stable.example.org", raw_key=draft.key.hex(), ca_file=None)
    profile = _decode_profile(canonical_json(old))
    src = release_source(profile, now=None)
    assert isinstance(src, HttpsSource) and src._origin == old["stable_origin"]
    with pytest.raises(UpdateError):
        release_source(replace(profile, stable_origin="http://untrusted.example.org"), now=None)
    with pytest.raises(UpdateError):
        _decode_profile(canonical_json(dict(old, source="github-official-v1")))
    with pytest.raises(UpdateError):
        _decode_profile(canonical_json({k: v for k, v in old.items() if k != "stable_origin"}))


def test_github_factory_has_only_the_pinned_key_and_clock(draft, monkeypatch):
    clock = object()
    monkeypatch.setenv("GITHUB_TOKEN", "not-a-real-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.org")
    monkeypatch.setitem(sys.modules, "pivot_release_update.github_source", SimpleNamespace(
        GitHubSource=lambda **kwargs: kwargs))
    profile = _decode_profile(canonical_json(draft.profile))
    assert release_source(profile, now=clock) == dict(public_key=draft.key, now=clock)
    with pytest.raises(UpdateError):
        release_source(replace(profile, source="guessed"), now=clock)
    with pytest.raises(UpdateError):
        release_source(replace(profile, stable_origin="https://other.example.org"), now=clock)

    def blocked(**kwargs):
        raise UpdateError("unavailable")
    monkeypatch.setitem(sys.modules, "pivot_release_update.github_source", SimpleNamespace(GitHubSource=blocked))
    with pytest.raises(UpdateError, match="unavailable"):
        release_source(profile, now=clock)


@pytest.mark.parametrize("change", [
    {"v": True}, {"v": 1}, {"v": 3}, {"v": 2.0}, {"source": "mirror"}, {"token": "fake"},
    {"repo": "another/repo"}, {"branch": "other"}, {"url": "https://mirror.example.org"},
    {"stable_origin": None}, {"ca_file": None}, {"controller_uid": True}, {"app_uid": 7721},
    {"app_uid": 0}, {"raw_key": ""}, {"raw_key": "0" * 64}, {"raw_key": "A" * 64},
    {"installation": 8}, {"db_description": "/tmp/x/../y"}, {"base_digest": None},
    {"release_root": "relative"}, {"public_origin": "http://work.example.org/path"},
    {"public_origin": "http://name@work.example.org"}, {"public_origin": "https://work.example.org"},
])
def test_closed_profile(draft, change):
    with pytest.raises(UpdateError):
        _decode_profile(canonical_json({**draft.profile, **change}))


@pytest.mark.parametrize("issue", [
    "wrong-pin", "private-key", "trailing", "duplicate", "key-in-host", "host-token",
    "key-hardlink", "key-symlink", "host-symlink", "large-host", "out-symlink", "non-private-parent", "out-parent-link",
])
def test_no_inferred_trust_or_replacing_files(draft, tmp_path, issue):
    host, key, pin, output = draft.host_file, draft.key_file, draft.digest, draft.output
    if issue == "wrong-pin":
        pin = "0" * 64
    if issue in ("private-key", "trailing"):
        bad = (draft.signing_key.private_bytes_raw() if issue == "private-key"
               else key.read_bytes() + b"\n")
        key.write_bytes(bad)
        pin = sha256(bad).hexdigest()
    if issue == "duplicate":
        host.write_bytes(b'{"app_uid":7777,' + host.read_bytes()[1:])
    if issue == "key-in-host":
        host.write_bytes(canonical_json(draft.profile))
    if issue == "host-token":
        host.write_bytes(canonical_json(dict(draft.host, token="fake")))
    if issue == "large-host":
        host.write_bytes(host.read_bytes().ljust(8193))
    if issue == "key-hardlink":
        os.link(key, tmp_path / "alias.pem")
    if issue == "key-symlink":
        key = tmp_path / "key-link"
        key.symlink_to(draft.key_file)
    if issue == "host-symlink":
        host = tmp_path / "host-link"
        host.symlink_to(draft.host_file)
    if issue == "out-symlink":
        output.symlink_to(key)
    if issue == "non-private-parent":
        output = tmp_path / "shared" / "profile"
        output.parent.mkdir()
        output.parent.chmod(0o750)
    if issue == "out-parent-link":
        output = tmp_path / "alias" / "profile"
        output.parent.symlink_to(tmp_path, target_is_directory=True)
    before = key.read_bytes()
    with pytest.raises((OSError, UpdateError)):
        prepare(host, key, pin, output)
    assert key.read_bytes() == before
    assert not os.path.lexists(output) or issue == "out-symlink" and output.is_symlink()


def test_app_slot_still_checks_instance_and_caller(draft):
    profile = _decode_profile(canonical_json(draft.profile))
    with pytest.raises(UpdateError, match="UID or installation"):
        app_slot(replace(profile, app_uid=os.geteuid()), "different-instance")
    with pytest.raises(UpdateError, match="UID or installation"):
        app_slot(replace(profile, app_uid=os.geteuid() + 1), profile.installation)
