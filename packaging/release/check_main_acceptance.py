"""Refuse a release tag unless its commit is already accepted on main.

Run this before creating the tag. A tag that fails afterwards still consumes its
version number; protected tags cannot be moved or reused.
"""
import argparse
import http.client
import json
import os
import re
import sys
from urllib.parse import quote

REPO = "Frankly666/pivot-agent-console"
CHECK = "Main release line"
SHA = re.compile(r"[0-9a-f]{40}")


class Refusal(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Refusal(message)


def github_get(path, token):
    headers = {
        "User-Agent": "pivot-main-release-line",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Accept-Encoding": "identity",
        "Authorization": "Bearer " + token,
    }
    connection = http.client.HTTPSConnection("api.github.com", timeout=20)
    try:
        connection.request("GET", path, headers=headers)
        reply = connection.getresponse()
        if reply.status != 200 or reply.getheader("Link"):
            raise Refusal("GitHub main acceptance evidence is incomplete")
        body = reply.read(1024 * 1024 + 1)
    finally:
        connection.close()
    require(0 < len(body) <= 1024 * 1024, "GitHub main acceptance evidence is incomplete")
    try:
        document = json.loads(body)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise Refusal("GitHub main acceptance evidence is incomplete") from exc
    require(isinstance(document, dict), "GitHub main acceptance evidence is incomplete")
    return document


def accepted(commit, token, fetch=github_get):
    require(isinstance(commit, str) and SHA.fullmatch(commit), "release commit must be a full SHA")
    require(isinstance(token, str) and token and "\n" not in token, "main acceptance check needs a read token")
    compared = fetch(f"/repos/{REPO}/compare/{commit}...main", token)
    base = compared.get("merge_base_commit") or {}
    require(compared.get("status") in {"ahead", "identical"} and base.get("sha") == commit,
            "release commit is not on main")
    runs = fetch(
        f"/repos/{REPO}/commits/{commit}/check-runs?check_name={quote(CHECK)}&per_page=100",
        token,
    )
    checks = runs.get("check_runs")
    require(isinstance(checks, list) and runs.get("total_count") == len(checks) <= 100,
            "main check evidence is incomplete")
    matched = [item for item in checks if item.get("name") == CHECK and item.get("head_sha") == commit]
    require(matched, "main release-line check is missing")
    latest = max(matched, key=lambda item: item.get("id") if type(item.get("id")) is int else -1)
    require(latest.get("status") == "completed" and latest.get("conclusion") == "success",
            "main release-line check did not succeed")
    return latest["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    accepted(args.commit, token)
    print(f"main acceptance passed for {args.commit}")


if __name__ == "__main__":
    try:
        main()
    except Refusal as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("main acceptance check failed")
