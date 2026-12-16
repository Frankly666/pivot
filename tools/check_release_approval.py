"""Offline stable-release preflight. Does not sign, approve, publish or activate."""
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from . import first_install, launch_managed_web as launch, prepare_unsigned_release as prep, stage_release as stage

DOMAIN = b"Pivot public stable approval v1\0"
FORMAL_FIELDS = {"version", "sequence", "published_at", "expires_at"}
SOURCE_REF = re.compile(r"refs/heads/release/(?:[A-Za-z0-9][A-Za-z0-9_-]{0,62})(?:/[A-Za-z0-9][A-Za-z0-9_-]{0,62})*")
SMALL = 64 * 1024


def matches(value, pattern):
    return type(value) is str and pattern.fullmatch(value) is not None


def trust_policy(raw):
    d = stage.canonical(raw)
    stage.require(d.keys() == {"v", "kind", "repository", "repository_id", "source_ref", "foundation_sha256",
                              "release_public_key_hex", "review_public_key_hex", "prior"}
                  and stage.positive(d["v"], 1) and d["kind"] == "pivot-stable-maintainer-trust-v1"
                  and d["repository"] == stage.REPO and type(d["repository_id"]) is int and d["repository_id"] == stage.REPO_ID
                  and matches(d["source_ref"], SOURCE_REF)
                  and matches(d["foundation_sha256"], stage.HEX), "Invalid independently provisioned trust")
    keys = [d["release_public_key_hex"], d["review_public_key_hex"]]
    stage.require(all(matches(key, stage.HEX) and key != "0" * 64 for key in keys) and keys[0] != keys[1],
                  "Require distinct independently provisioned public keys")
    prior = d["prior"]
    if prior is not None:
        stage.require(type(prior) is dict and prior.keys() == {"channel_head", "version", "sequence", "build_id"}
                      and matches(prior["channel_head"], prep.SHA) and matches(prior["build_id"], prep.SHA)
                      and stage.positive(prior["sequence"]), "Incomplete prior stable identity")
        stage.version(prior["version"])
    return d


def reviewer_approved(raw, signature, public_key, values):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    stage.require(len(signature) == 64, "Missing detached review signature")
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, DOMAIN + raw)
    except (InvalidSignature, ValueError):
        raise stage.Mismatch("Independent review signature failed") from None
    stage.require(raw == prep.canonical(values), "Approval is for different material or channel state")


def verified_archive(path, manifest, evidence):
    with open(path, "rb", opener=lambda n, f: os.open(n, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
        info = os.fstat(stream.fileno())
        stage.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
                      and info.st_nlink == 1 and info.st_size == manifest["archive_size"],
                      "Incorrect archive type, permissions or exact size")
        stage.require(hashlib.file_digest(stream, "sha256").hexdigest() == manifest["archive_sha256"],
                      "Archive digest does not match")
        with tempfile.TemporaryDirectory(prefix="pivot-preflight-") as tmp:
            payload = Path(tmp) / "payload"
            stage.extract(stream, payload, manifest["files"])
            launch.exactly_signed(payload, manifest["files"], manifest["archive_size"], stage)
            web = payload / "frontend/dist"
            files = prep.vetted_frontend(web, includes_notices=True)
            prep.read_disclosures(web / "notices")
            html = files["frontend/dist/index.html"]
            refs = prep.WebReferences(files)
            refs.feed(html.decode("utf-8"))
            refs.close()
            entry, name = first_install.web_entry(html, manifest["files"])
            stage.require(refs.entry == [name], "Reviewed module differs from first-launch protocol")
            stage.require(evidence.get("entry") == entry and evidence.get("entry_sha256") == manifest["files"][name]
                          and evidence.get("index_sha256") == prep.digest(html), "Reviewed Web entry does not match")
        after = os.fstat(stream.fileno())
        stage.require((info.st_mtime_ns, info.st_size) == (after.st_mtime_ns, after.st_size),
                      "Archive changed during offline verification")


def check(checkout, trust, candidate, signed):
    candidate, signed = stage.private_root(candidate), stage.private_root(signed)
    trust_dir = stage.private_root(trust.parent)
    stage.require(not any(trust_dir.is_relative_to(p) or p.is_relative_to(trust_dir) for p in (signed, candidate))
                  and not candidate.is_relative_to(signed) and not signed.is_relative_to(candidate),
                  "Trust, unsigned candidate and signed review must be separate directories")
    policy = trust_policy(launch.read_private(trust, SMALL, stage))
    read = launch.read_private
    feed = read(signed / "feed.json", stage.MAX_FEED, stage)
    approval = read(signed / "approval.json", SMALL, stage)
    signature = read(signed / "approval.sig", 64, stage)
    acceptance = read(signed / "acceptance-record.json", SMALL, stage)
    record = stage.canonical(acceptance)
    stage.require(record.keys() == {"v", "kind", "checks", "assessment_sha256"} and stage.positive(record["v"], 1)
                  and record["kind"] == "pivot-first-stable-acceptance-v1"
                  and record["checks"] == {"rights": "approved", "rebuild": "verified",
                                           "foundation": "verified", "initial_install": "verified"}
                  and matches(record["assessment_sha256"], stage.HEX), "Incomplete independent acceptance record")
    draft = read(candidate / "manifest.UNSIGNED.json", 262144, stage)
    evidence_raw = read(candidate / "evidence.json", SMALL, stage)
    evidence = stage.canonical(evidence_raw)

    m = stage.verify_feed(feed, bytes.fromhex(policy["release_public_key_hex"]))
    stage.require(draft == prep.canonical(m | dict.fromkeys(FORMAL_FIELDS)),
                  "Only the four formal fields can be filled after unsigned preparation")
    source_sha, tree = m["build_id"], evidence.get("tree")
    stage.require(evidence.get("state") == "unsigned_review_only" and evidence.get("build_id") == source_sha
                  and matches(tree, prep.SHA) and evidence.get("draft_sha256") == prep.digest(draft)
                  and evidence.get("archive_sha256") == m["archive_sha256"]
                  and evidence.get("file_count") == len(m["files"]), "Candidate evidence differs from verified feed")

    previous = policy["prior"]
    if previous is None:
        stage.require(m["sequence"] == 1, "Initial stable publication must use sequence 1")
    else:
        stage.require(stage.version(m["version"]) > stage.version(previous["version"])
                      and m["sequence"] == previous["sequence"] + 1
                      and source_sha != previous["build_id"], "Stable publication is not a new successor")
        # A new stable pointer would reach existing users. This first-release
        # gate must not authorize that before a real upgrade is approved.
        raise stage.Mismatch("Successor publication requires a separate update acceptance gate")
    expected_head = None
    envelope = stage.canonical(feed)
    base = stage.unpack(envelope["foundation_b64"], stage.SIDECARS["foundation_b64"][1])
    stage.require(base == prep.canonical({"v": 1, "base_sha256": policy["foundation_sha256"]})
                  and evidence.get("foundation_candidate_sha256") == policy["foundation_sha256"],
                  "Candidate targets a different foundation")

    compat = stage.canonical(stage.unpack(envelope["compatibility_b64"], stage.SIDECARS["compatibility_b64"][1]))
    expected_compat = {
        "v": 1, "build_id": source_sha, "entry": evidence.get("entry"), "entry_sha256": evidence.get("entry_sha256"),
        "index_sha256": evidence.get("index_sha256"), "initial_install_only": True, "schema": m["schema"],
        "status": "reviewed", "updater_protocol": m["updater_protocol"], "upgrade": "blocked",
        "worker_protocol": m["worker_protocol"],
    }
    notes = stage.canonical(stage.unpack(envelope["notes_b64"], stage.SIDECARS["notes_b64"][1]))
    stage.require(prep.canonical(compat) == prep.canonical(expected_compat)
                  and notes.keys() == {"v", "build_id", "title", "summary"}
                  and stage.positive(notes["v"], 1) and notes["build_id"] == source_sha,
                  "Default review placeholders cannot be formalized; prepare explicit first-install metadata")
    prep.note_fields(notes["title"], notes["summary"])

    expected = {
        "v": 1, "decision": "approved-for-public-stable",
        "repository": stage.REPO, "repository_id": stage.REPO_ID,
        "source_ref": policy["source_ref"], "source_commit": source_sha, "source_tree": tree,
        "expected_channel_head": expected_head, "acceptance_sha256": prep.digest(acceptance),
        "draft_sha256": prep.digest(draft), "evidence_sha256": prep.digest(evidence_raw),
        "feed_sha256": prep.digest(feed),
    }
    reviewer_approved(approval, signature, bytes.fromhex(policy["review_public_key_hex"]), expected)
    objects = prep.object_map(checkout, source_sha, tree)
    sources = {n for n in objects if n.split("/")[0] in launch.ROOT_PACKAGES and n.endswith(".py")}
    sidecars = {name for name, _ in stage.SIDECARS.values()}
    stage.require({f"{name}/__init__.py" for name in launch.ROOT_PACKAGES} <= sources
                  and sources == {n for n in m["files"] if not n.startswith("frontend/dist/")} - sidecars,
                  "Declared source package files differ from the reviewed Git commit")
    remaining = prep.MAX_INPUT
    for name in sorted(sources):
        data = prep.git_blob(checkout, objects, name, min(remaining, prep.MAX_FILE))
        stage.require(prep.digest(data) == m["files"][name], "Source blob digest does not match reviewed Git")
        remaining -= len(data)
    asset = m["archive_sha256"] + ".tar"
    verified_archive(candidate / asset, m, evidence)
    return {"state": "offline_checks_passed", "repository": stage.REPO, "repository_id": stage.REPO_ID,
            "source_ref": policy["source_ref"], "build_id": source_sha, "tree": tree,
            "tag": "v" + m["version"], "sequence": m["sequence"], "asset_name": asset,
            "asset_sha256": m["archive_sha256"], "archive_size": m["archive_size"],
            "signed_feed_sha256": expected["feed_sha256"], "expected_previous_channel_head": expected_head,
            "channel_ref": "refs/heads/release-channel", "channel_path": "stable/feed.json",
            "remote_verified": False, "published": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("checkout", "trust", "candidate", "signed"):
        parser.add_argument("--" + name, type=Path, required=True)
    try:
        result = check(**vars(parser.parse_args(argv)))
    except (ImportError, OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError):
        parser.exit(2, "Offline preflight failed: verify local trust, approved hashes and publication inputs.\n")
    print(prep.canonical(result).decode("ascii"))


if __name__ == "__main__":
    main()
