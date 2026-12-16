"""Synthetic tests for the offline publication metadata check."""

import copy
import tempfile
import unittest
from pathlib import Path

from tools.check_release_publication import (
    REPO, REPO_ID, LIMIT, Mismatch, check, read_json,
)

TAG = "v1.0.0"
NAME = "install-manifest.json"
REPOSITORY = {
    "id": REPO_ID, "full_name": REPO, "private": False, "archived": False,
    "visibility": "public",
}
ASSET_URL = f"https://github.com/{REPO}/releases/download/{TAG}/{NAME}"
RELEASE = {
    "tag_name": TAG, "draft": False, "prerelease": False, "immutable": True,
    "html_url": f"https://github.com/{REPO}/releases/tag/{TAG}",
    "assets": [{
        "name": NAME, "browser_download_url": ASSET_URL,
        "state": "uploaded", "size": 1, "digest": "sha256:" + "a" * 64,
    }],
}


class MetadataTest(unittest.TestCase):
    def test_exact_metadata(self):
        check(REPOSITORY, RELEASE, TAG, [NAME])

    def test_repository_identity(self):
        for key, value in (("id", str(REPO_ID)), ("private", 0),
                           ("archived", True), ("full_name", "Else/Else"),
                           ("visibility", "internal")):
            with self.subTest(key=key), self.assertRaises(Mismatch):
                check(REPOSITORY | {key: value}, RELEASE, TAG, [NAME])

    def test_release_state(self):
        for key, value in (("tag_name", "v1.0.1"), ("draft", True),
                           ("prerelease", True), ("immutable", 1),
                           ("html_url", RELEASE["html_url"] + "?x=1")):
            with self.subTest(key=key), self.assertRaises(Mismatch):
                check(REPOSITORY, RELEASE | {key: value}, TAG, [NAME])

    def test_required_asset_metadata(self):
        for key, value in (
            ("state", "new"), ("size", True), ("size", 0),
            ("digest", None), ("digest", "sha256:" + "A" * 64),
            ("browser_download_url", ASSET_URL + "#x"),
            ("browser_download_url", ASSET_URL.replace("github.com/", "github.com@else/")),
            ("browser_download_url", ASSET_URL.replace("install-", "%69nstall-")),
        ):
            release = copy.deepcopy(RELEASE)
            release["assets"][0][key] = value
            with self.subTest(key=key), self.assertRaises(Mismatch):
                check(REPOSITORY, release, TAG, [NAME])

    def test_missing_and_duplicate_assets(self):
        for assets in ([], RELEASE["assets"] * 2):
            with self.assertRaises(Mismatch):
                check(REPOSITORY, RELEASE | {"assets": assets}, TAG, [NAME])

    def test_expectations(self):
        for tag, assets in (("v01.0.0", [NAME]), ("v1.0.0-rc1", [NAME]),
                            (TAG, []), (TAG, [NAME, NAME]), (TAG, ["../manifest"])):
            with self.assertRaises(Mismatch):
                check(REPOSITORY, RELEASE, tag, assets)

    def test_reject_bad_json(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "meta"
            for data in (b'{"key":{"n":1,"n":2}}', b'{"key":NaN}', b" " * (LIMIT + 1)):
                file.write_bytes(data)
                with self.assertRaises(Mismatch):
                    read_json(file)
