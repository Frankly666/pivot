"""Offline metadata check. Does not download, authenticate, or approve artifacts."""

import argparse
import json
import re
from pathlib import Path

REPO = "Frankly666/pivot-agent-console"
REPO_ID = 1487027785
LIMIT = 2 * 1024 * 1024


class Mismatch(ValueError):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Mismatch("Duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_):
    raise Mismatch("Invalid JSON constant")


def read_json(path):
    with Path(path).open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise Mismatch("Input exceeds size limit")
    return json.loads(data, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def check(repo, release, tag, required_assets):
    # Both response captures must be obtained separately from trusted GitHub API
    # endpoints by the caller. Their provenance is not proven by this tool.
    if (
        type(repo) is not dict
        or type(repo.get("id")) is not int or repo["id"] != REPO_ID
        or repo.get("full_name") != REPO or repo.get("private") is not False
        or repo.get("archived") is not False or repo.get("visibility") != "public"
    ):
        raise Mismatch("Repository metadata does not match")
    if not re.fullmatch(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", tag):
        raise Mismatch("Invalid expected stable tag")
    if (
        not required_assets or len(set(required_assets)) != len(required_assets)
        or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name)
                   for name in required_assets)
    ):
        raise Mismatch("Invalid expected asset names")
    if (
        type(release) is not dict or release.get("tag_name") != tag
        or release.get("draft") is not False or release.get("prerelease") is not False
        or release.get("immutable") is not True
        or release.get("html_url") != f"https://github.com/{REPO}/releases/tag/{tag}"
    ):
        raise Mismatch("Stable release metadata does not match")
    assets = release.get("assets")
    if type(assets) is not list or len(assets) > 1000:
        raise Mismatch("Invalid asset listing")
    seen = set()
    for asset in assets:
        name = asset.get("name") if type(asset) is dict else None
        if type(name) is not str or name in seen:
            raise Mismatch("Invalid or duplicate asset name")
        seen.add(name)
        if name not in required_assets:
            continue
        if (
            asset.get("state") != "uploaded" or type(asset.get("size")) is not int
            or asset["size"] <= 0 or type(asset.get("digest")) is not str
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset["digest"])
            or asset.get("browser_download_url") !=
               f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        ):
            raise Mismatch("Required asset metadata does not match")
    if not set(required_assets).issubset(seen):
        raise Mismatch("Required asset is missing")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository-json", required=True)
    parser.add_argument("--release-json", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--asset", required=True, action="append")
    args = parser.parse_args(argv)
    try:
        check(read_json(args.repository_json), read_json(args.release_json),
              args.tag, args.asset)
    except Mismatch as err:
        parser.exit(2, f"{err}\n")
    except (OSError, ValueError, RecursionError):
        parser.exit(2, "Could not read valid bounded metadata JSON\n")
    print("Release metadata matched. Artifact bytes, signatures, and installation not verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
