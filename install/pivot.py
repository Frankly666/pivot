"""Pivot V1 Linux first install. Run ONLY after independent bootstrap SHA verification, with python3 -I -B."""
import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import http.client
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import platform
import pwd
import re
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import zlib
from urllib.parse import urlsplit

MIB = 1024 * 1024
SHA = r"[0-9a-f]{64}"
VERSION = r"(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}"
MAGPIE = "https://usemagpie.ai/files/v0.1.5565/magpie-cli-linux-amd64"
MAGPIE_SHA = "a934c87fe4b876a6736f68bf1ef047a81391693b81e6965f1c9fae09c4bf504c"
FIELDS = frozenset("""
v purpose channel version build_id build_tree os arch sequence published_at expires_at
bootstrap_sha256 bootstrap_size archive_sha256 archive_size files file_sizes
magpie_url magpie_sha256 magpie_size
""".split())
SOURCE_FIELDS = (FIELDS - {"archive_sha256", "archive_size"}) | {"mode"}
REQUIRED = frozenset("""
deploy/preview.py deploy/preview_web.py deploy/cloud_service.py deploy/cloud_web.py
deploy/magpie-release.lock frontend/dist/index.html pivot_app/main.py alembic.ini pyproject.toml
""".split())
SOURCE_PACKAGES = ("pivot_ai", "pivot_app", "pivot_cloud", "pivot_im", "pivot_ledger",
                   "pivot_loop", "pivot_release_update", "pivot_tools", "pivot_worker")
SOURCE_REQUIRED = REQUIRED | frozenset(f"{name}/__init__.py" for name in SOURCE_PACKAGES) | frozenset("""
pivot_app/cloud_business.py pivot_cloud/auth.py pivot_cloud/gateway.py pivot_cloud/peer.py pivot_cloud/routes.py
pivot_worker/host.py migrations/env.py migrations/script.py.mako migrations/versions/0001_initial_9_tables.py
migrations/versions/0002_jobs_available_at.py migrations/versions/0003_scopes.py
agent/SYSTEM.md agent/rules/routing.md agent/rules/safety.md skills/pivot-super-agent/SKILL.md
plugins/input-only.json plugins/portable-readonly.json plugins/ide-review-sync/plugin.yaml plugins/ide-review-sync/run.sh
wheelhouse/requirements.txt packaging/install/README.md packaging/install/AGENT-INSTALL.md
packaging/install/knot-devcloud-domain.json
""".split()) | frozenset(path for plugin in ("research", "code-change", "external-publish")
                         for path in (f"plugins/{plugin}/plugin.yaml", f"plugins/{plugin}/skills/{plugin}/SKILL.md"))
SOURCE_PREFIXES = ("frontend/dist/", "deploy/", "migrations/", "plugins/", "skills/", "wheelhouse/",
                   *(name + "/" for name in SOURCE_PACKAGES))
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


class Blocked(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Blocked(message)


def matches(pattern, value):
    return type(value) is str and bool(re.fullmatch(pattern, value, re.ASCII))


def number(value, limit, minimum=1):
    return type(value) is int and minimum <= value <= limit


def sha(data):
    return hashlib.sha256(data).hexdigest()


def authority(url, scheme="https"):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    port = parsed.port
    suffix = f":{port}" if port else ""
    require(url == f"{scheme}://{host}{suffix}" and len(host) <= 253 and "." in host
            and port != {"https": 443, "http": 80}[scheme] and not host.endswith((".local", ".localhost", ".internal"))
            and matches(r"[a-z][a-z0-9-]{1,62}", host.rsplit(".", 1)[1])
            and all(matches(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in host.split(".")),
            f"需要已获准的 {scheme.upper()} 域名，不要附路径、凭据、IP、默认端口或尾斜线。")
    return host + suffix


def physical(path):
    require(path.is_absolute() and path.resolve() == path, "请使用绝对路径，不能经过链接或上级跳转。")
    return path


def local_file(path):
    physical(path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "只接受独立普通文件。")
    return path.open("rb")


@contextmanager
def fetch(source, path):
    if isinstance(source, Path):
        with local_file(source / path.lstrip("/")) as stream:
            yield stream
        return
    connection = http.client.HTTPSConnection(authority(source), timeout=20, context=ssl.create_default_context())
    try:
        connection.request("GET", path, headers={"Accept-Encoding": "identity"})
        with connection.getresponse() as response:
            require(response.status == 200 and response.getheader("Content-Encoding", "identity") == "identity",
                    f"下载失败（HTTP {response.status}），拒绝重定向或异常编码。")
            yield response
    finally:
        connection.close()


def write_verified(stream, target, length, expected, *, member_only=False):
    h = hashlib.sha256()
    with target.open("xb") as out:
        while length:
            chunk = stream.read(min(length, MIB))
            require(chunk, "制品没有下载完整。")
            length -= len(chunk)
            out.write(chunk)
            h.update(chunk)
        require((member_only or not stream.read(1)) and h.hexdigest() == expected, "制品长度或 SHA-256 不符。")


def verify_signature(raw, signature, pem, trusted_sha, tmp):
    require(0 < len(raw) <= MIB and len(signature) == 64 and len(pem) < 2048
            and matches(SHA, trusted_sha) and sha(pem) == trusted_sha,
            "清单、签名或独立钉住的发布公钥不匹配。")
    lines = pem.splitlines()
    require(len(lines) >= 3 and lines[0] == b"-----BEGIN PUBLIC KEY-----"
            and lines[-1] == b"-----END PUBLIC KEY-----", "需要 Ed25519 公钥。")
    der = base64.b64decode(b"".join(lines[1:-1]), validate=True)
    require(len(der) == 44 and der[:12] == bytes.fromhex("302a300506032b6570032100"), "仅接受 Ed25519。")
    for name, data in [("manifest.json", raw), ("manifest.sig", signature), ("key.der", der)]:
        (tmp / name).write_bytes(data)
    command = ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
               "-inkey", "key.der", "-rawin", "-in", "manifest.json", "-sigfile", "manifest.sig"]
    require(subprocess.run(command, cwd=tmp, env=ENV, capture_output=True, timeout=10).returncode == 0,
            "首装清单验签失败。")


def inspect(raw, version, now, *, snapshot=None):
    data = json.loads(raw)
    source = snapshot is not None
    require(isinstance(data, dict) and set(data) == (SOURCE_FIELDS if source else FIELDS)
            and json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode() == raw,
            "不是规范的首装清单。")
    purpose, channel = ("pivot-intranet-source-v1", "internal-candidate") if source else (
        "pivot-first-install", "private-rc")
    stable = source and getattr(snapshot, "github_stable", False) is True
    if stable:
        channel = "stable"
    require(data["purpose"] == purpose and data["channel"] == channel
            and number(data["v"], 1) and number(data["sequence"], 2**53 - 1)
            and data["os"] == "linux" and data["arch"] == "x86_64"
            and matches(VERSION, version) and data["version"] == version
            and all(matches(r"[0-9a-f]{40}", data[k]) for k in ("build_id", "build_tree")),
            "发行渠道、系统、版本或构建不匹配。")
    if source:
        require(data["mode"] == "intranet-http"
                and data["build_id"] == snapshot.build_commit and data["build_tree"] == snapshot.build_tree
                and data["bootstrap_sha256"] == snapshot.bootstrap_sha256,
                "快照模式、构建提交、Git tree 或独立引导器摘要与批准记录不符。")
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    start, end = [datetime.strptime(data[k], fmt).replace(tzinfo=timezone.utc)
                  for k in ("published_at", "expires_at")]
    require(start <= now < end and (data["expires_at"] == NATIVE_TIME if stable else end <= start + timedelta(days=30)), "清单已过期或本机时间不正确。")
    bootstrap = Path(__file__).read_bytes()
    require(number(data["bootstrap_size"], MIB) and len(bootstrap) == data["bootstrap_size"]
            and sha(bootstrap) == data["bootstrap_sha256"], "引导器版本不匹配。")
    require(data["magpie_url"] == MAGPIE and data["magpie_sha256"] == MAGPIE_SHA
            and data["magpie_size"] == 98754722 and type(data["magpie_size"]) is int,
            "Magpie 不是已锁定的官方版本。")
    files, sizes = data["files"], data["file_sizes"]
    required = STABLE_REQUIRED if stable else SOURCE_REQUIRED if source else REQUIRED
    require(isinstance(files, dict) and isinstance(sizes, dict)
            and required <= files.keys() == sizes.keys() and len(files) <= 6000,
            "不完整的安装文件清单。")
    if not source:
        require(matches(SHA, data["archive_sha256"]) and number(data["archive_size"], 512 * MIB),
                "不支持的安装归档大小或摘要。")
    for name, digest in files.items():
        parts = name.split("/")
        require(all(s not in ("", ".", "..") and len(s.encode()) <= 255 for s in parts)
                and parts[0] not in {"bin", ".git", "private-data", "state", "runtime"}
                and "\\" not in name and name.isprintable() and len(name.encode()) <= 1024
                and matches(SHA, digest) and number(sizes[name], 512 * MIB, 0), "文件清单异常。")
        if source:
            require(matches(r"[A-Za-z0-9._/-]+", name) and not any(p.startswith(".") for p in parts)
                    and (name in SOURCE_REQUIRED or name.startswith(SOURCE_PREFIXES)),
                    "快照含未获准的运行路径。")
    require(sum(sizes.values()) <= 1024 * MIB, "安装制品超出展开上限。")
    return data


def unpack(archive, target, data):
    # Authenticate the exact compressed file first. Bound the plaintext incl. headers and gzip trailer.
    target.mkdir(mode=0o700)
    seen = set()
    with gzip.open(archive, "rb") as gz, tempfile.TemporaryFile(dir=archive.parent) as buf:
        remaining = sum(data["file_sizes"].values()) + 16 * MIB
        while chunk := gz.read(MIB):
            remaining -= len(chunk)
            require(remaining >= 0, "归档展开超出清单上限。")
            buf.write(chunk)
        buf.seek(0)
        with tarfile.open(fileobj=buf, mode="r:") as package:
            for member in package:
                name = member.name
                require(member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
                        and member.sparse is None and not member.linkname and name not in seen
                        and name in data["files"] and member.size == data["file_sizes"][name],
                        "归档含非普通文件、重复文件、未登记文件或长度不匹配。")
                dest = target / name
                dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with package.extractfile(member) as stream:
                    write_verified(stream, dest, member.size, data["files"][name])
                seen.add(name)
            buf.seek(package.offset)
            while chunk := buf.read(MIB):
                require(not chunk.strip(b"\x00"), "归档尾部含未登记内容。")
    require(seen == data["files"].keys(), "归档有文件缺失。")
    validate_magpie_lock(target)


def validate_magpie_lock(target):
    lock = json.loads((target / "deploy/magpie-release.lock").read_bytes())
    asset = lock["assets"]["linux-x86_64"]
    require(asset["sha256"] == MAGPIE_SHA and asset["url"] == MAGPIE, "制品内 Magpie 锁与签名不符。")


def acquire(args, tmp):
    source = args.source if args.source else physical(args.offline)
    prefix = f"/install/v1/{args.version}"
    with fetch(source, prefix + "/manifest.json") as stream:
        raw = stream.read(MIB + 1)
    with fetch(source, prefix + "/manifest.sig") as stream:
        signature = stream.read(65)
    with local_file(args.key) as stream:
        pem = stream.read(2048)
    verify_signature(raw, signature, pem, args.key_sha256, tmp)
    metadata = inspect(raw, args.version, datetime.now(timezone.utc))
    archive = tmp / "package.tar.gz"
    with fetch(source, f"/install/v1/blobs/{metadata['archive_sha256']}.tar.gz") as stream:
        write_verified(stream, archive, metadata["archive_size"], metadata["archive_sha256"])
    unpack(archive, tmp / "app", metadata)
    return metadata


@contextmanager
def snapshot_file(root, name, maximum):
    # Walk the physical tree by descriptors; reject links and special files before reading.
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        parts = root.parts[1:] + tuple(name.split("/"))
        for i, part in enumerate(parts, start=1):
            last = i == len(parts)
            next_fd = os.open(part, os.O_RDONLY | os.O_NOFOLLOW |
                              (os.O_NONBLOCK if last else os.O_DIRECTORY), dir_fd=fd)
            os.close(fd)
            fd = next_fd
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= maximum,
                "快照文件并非独立普通文件或超出长度限制。")
        with os.fdopen(os.dup(fd), "rb") as stream:
            yield stream
    finally:
        os.close(fd)


class FrontendEntries(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = set()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "module" and attributes.get("src"):
            self.scripts.add(attributes["src"])


# Independent bootstrap: stdlib only, no checkout imports or user-supplied download hosts.
REPOSITORY = "Frankly666/pivot-agent-console"
REPOSITORY_ID = 1487027785
SOURCE_LIMIT = 1040 * MIB
STABLE_REQUIRED = SOURCE_REQUIRED | frozenset({
    "deploy/release_service.py", "deploy/prepare_github_update_profile.py", "deploy/initialize_github_update.py",
})
CDN = "release-assets.githubusercontent.com"


def _object(items):
    obj = {}
    for key, value in items:
        require(key not in obj, "GitHub 元数据含重复字段。")
        obj[key] = value
    return obj


@contextmanager
def _official(host, path):
    require(host in ("api.github.com", "github.com", CDN) and path.startswith("/")
            and not path.startswith("//"), "不支持的 GitHub 来源。")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    roots = ssl.get_default_verify_paths()
    context.load_verify_locations(cafile=roots.openssl_cafile, capath=roots.openssl_capath)
    conn = http.client.HTTPSConnection(host, timeout=20, context=context)
    try:
        headers = {"User-Agent": "Pivot-Linux-Installer", "Accept-Encoding": "identity"}
        conn.request("GET", path, headers=headers)
        with conn.getresponse() as reply:
            require(reply.headers.get_all("Content-Encoding", []) in ([], ["identity"]),
                    "GitHub 返回不支持的编码。")
            yield reply
    finally:
        conn.close()


class Throttled(Blocked):
    def __init__(self, reply):
        retry = reply.headers.get("Retry-After", "")
        self.seconds = min(int(retry), 86400) if matches(r"[0-9]{1,8}", retry) else 3600
        super().__init__("GitHub 已限流，请稍后再试。")


def _metadata(path):
    with _official("api.github.com", f"/repos/{REPOSITORY}" + path) as reply:
        if reply.status in (403, 429):
            raise Throttled(reply)
        require(reply.status == 200, f"无法读取原仓正式发行记录（HTTP {reply.status}）；未切换来源。")
        raw = reply.read(MIB + 1)
    require(len(raw) <= MIB, "GitHub 元数据过大。")
    obj = json.loads(raw, object_pairs_hook=_object)
    require(type(obj) is dict, "无效的 GitHub 元数据。")
    return obj


NATIVE = "github-immutable-v1"
WORKFLOW = REPOSITORY + "/.github/workflows/tag-candidate.yml"
INDEX, BUNDLE = "pivot-release.json", "pivot-release.jsonl"
NATIVE_TIME = "9999-12-31T23:59:59Z"
SLOT_ROOTS = frozenset("pivot_app pivot_ai pivot_ledger pivot_loop pivot_tools pivot_im".split())
NATIVE_FIELDS = frozenset("""
v source repository repository_id tag commit tree version sequence source_name source_sha256
source_size manifest compat foundation notes
""".split())


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def verify_attestation(policy, raw, proof, commit, tag):
    """Only pinned offline gh verifies the exact index. Neither secrets nor the user's gh config are used."""
    require(0 < len(raw) <= MIB and 0 < len(proof) <= 2*MIB and len(proof.splitlines()) == 1
            and matches(r"v" + VERSION, tag) and matches(r"[a-f0-9]{40}", commit), "发布证明格式无效。")
    with tempfile.TemporaryDirectory(prefix=".pivot-proof-") as d:
        home = Path(d)
        (home / INDEX).write_bytes(raw)
        (home / BUNDLE).write_bytes(proof)
        with regular(policy.trusted_root, admin=True, maximum=2*MIB) as (fd, info):
            data = os.read(fd, 2*MIB + 1)
            require(sha(data) == info["sha256"] == policy.trusted_root_sha256, "受信根摘要不符。")
            (home / "roots.jsonl").write_bytes(data)
        with regular(policy.gh, admin=True, maximum=256*MIB) as (fd, info):
            require(info["sha256"] == policy.gh_sha256, "GitHub 验证器摘要不符。")
            argv = [str(policy.gh), "attestation", "verify", INDEX, "--repo", REPOSITORY,
                    "--bundle", BUNDLE, "--custom-trusted-root", "roots.jsonl",
                    "--signer-workflow", WORKFLOW, "--source-ref", "refs/tags/" + tag,
                    "--source-digest", commit, "--signer-digest", commit,
                    "--deny-self-hosted-runners", "--format", "json"]
            result = subprocess.run(argv, cwd=home, executable=f"/proc/self/fd/{fd}", pass_fds=(fd,),
                                    stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, timeout=30, env=dict(ENV, HOME=d, GH_CONFIG_DIR=d,
                                    GH_HOST="github.com", GH_NO_UPDATE_NOTIFIER="1", GH_PROMPT_DISABLED="1"))
    require(result.returncode == 0 and 0 < len(result.stdout) <= 4*MIB, "GitHub 构建证明验证失败。")
    output = json.loads(result.stdout, object_pairs_hook=_object)
    require(type(output) is list and len(output) == 1, "需要唯一有效的构建证明。")
    verified = output[0]["verificationResult"]
    cert = verified["signature"]["certificate"]
    statement = verified["statement"]
    require(cert["issuer"] == "https://token.actions.githubusercontent.com"
            and cert["runnerEnvironment"] == "github-hosted" and cert["buildSignerDigest"] == commit
            and cert.get("githubWorkflowTrigger", "push") == "push"
            and cert["sourceRepositoryIdentifier"] == str(REPOSITORY_ID)
            and cert["sourceRepositoryURI"] == "https://github.com/" + REPOSITORY
            and cert["sourceRepositoryRef"] == "refs/tags/" + tag and cert["sourceRepositoryDigest"] == commit
            and cert["buildSignerURI"] == "https://github.com/" + WORKFLOW + "@refs/tags/" + tag
            and verified["verifiedTimestamps"] and statement["predicateType"] == "https://slsa.dev/provenance/v1"
            and len(statement["subject"]) == 1 and statement["subject"][0]["name"] == INDEX
            and statement["subject"][0]["digest"]["sha256"] == sha(raw),
            "发行证明不属于原仓、批准工作流、本次标签或提交。")


def verified_index(policy, raw, proof, *, expected=None):
    """Recheck at every trust transition, including the independent initial slot."""
    doc = json.loads(raw, object_pairs_hook=_object)
    require(type(doc) is dict and doc.keys() == NATIVE_FIELDS and canonical(doc) == raw
            and number(doc["v"], 1) and doc["source"] == NATIVE and doc["repository"] == REPOSITORY
            and type(doc["repository_id"]) is int and doc["repository_id"] == REPOSITORY_ID
            and matches(VERSION, doc["version"]) and doc["tag"] == "v" + doc["version"]
            and number(doc["sequence"], 2**53 - 1) and matches(r"[a-f0-9]{40}", doc["commit"])
            and matches(r"[a-f0-9]{40}", doc["tree"]) and number(doc["source_size"], SOURCE_LIMIT)
            and doc["source_name"] == f"pivot-{doc['version']}-linux-amd64-source.tar"
            and matches(SHA, doc["source_sha256"]), "正式发布索引格式错误。")
    if expected is not None:
        require((doc["version"], doc["commit"], doc["tree"]) == expected, "版本、提交或源码树不匹配。")
    verify_attestation(policy, raw, proof, doc["commit"], doc["tag"])
    manifest = doc["manifest"]
    require(manifest["version"] == doc["version"] and manifest["build_id"] == doc["commit"]
            and number(manifest["sequence"], 2**53 - 1) and manifest["sequence"] == doc["sequence"]
            and manifest["channel"] == "stable" and manifest["expires_at"] == NATIVE_TIME
            and manifest["os"] == "linux" and manifest["arch"] == "amd64"
            and matches(SHA, manifest["archive_sha256"]) and number(manifest["archive_size"], 512*MIB)
            and manifest["published_at"] <= datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "发行索引与更新清单冲突。")
    for name, key in (("base", "foundation"), ("compat", "compat"), ("notes", "notes")):
        require(sha(canonical(doc[key])) == manifest["files"][f"pivot_app/release_{name}.json"],
                "更新元信息与构建证明冲突。")
    return doc


def compare_projection(first, doc):
    """Both archives must represent the same overlay and the approved fixed runtime."""
    basis = {k: v for k, v in first["files"].items() if k.split("/", 1)[0] not in SLOT_ROOTS
             and not k.startswith(("frontend/dist/", "packaging/install/"))}
    overlay = {k: v for k, v in first["files"].items() if k.split("/", 1)[0] in SLOT_ROOTS
               or k.startswith("frontend/dist/")}
    meta = {"pivot_app/release_" + k + ".json" for k in ("base", "compat", "notes")}
    updates = doc["manifest"]["files"]
    require((first["build_id"], first["build_tree"], first["version"], first["sequence"]) ==
            (doc["commit"], doc["tree"], doc["version"], doc["sequence"])
            and first["published_at"] == doc["manifest"]["published_at"]
            and first["expires_at"] == doc["manifest"]["expires_at"]
            and doc["foundation"] == {"v": 1, "base_sha256": sha(canonical(basis))}
            and overlay.keys().isdisjoint(meta) and updates.keys() == overlay.keys() | meta
            and all(updates[k] == v for k, v in overlay.items()), "首装与更新基础或可执行内容不一致。")


def asset_ids(release):
    return tuple(sorted((a["name"], a["state"], a["size"], a["digest"], a["browser_download_url"])
                        for a in release["assets"]))


def native_release(policy, tmp, release, *, expected=None):
    """Only latest non-prerelease, immutable, exactly four assets and offline verified provenance."""
    tag = release["tag_name"]
    require(matches("v" + VERSION, tag) and number(release["id"], 2**63-1), "无效的正式版标记。")
    name = f"pivot-{tag[1:]}-linux-amd64-source.tar"
    repo = _metadata("")
    require(type(repo.get("id")) is int and repo["id"] == REPOSITORY_ID
            and repo.get("full_name") == REPOSITORY and repo.get("visibility") == "public"
            and repo.get("private") is False and repo.get("archived") is False,
            "仓库身份不一致。")
    require(release.get("tag_name") == tag and release.get("immutable") is True
            and release.get("draft") is False and release.get("prerelease") is False
            and release.get("html_url") == f"https://github.com/{REPOSITORY}/releases/tag/{tag}"
            and matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", release.get("published_at")),
            "只接受原仓已发布且不可变的正式稳定版。")
    ref = _metadata("/git/ref/tags/" + tag)
    obj = ref.get("object")
    require(ref.get("ref") == "refs/tags/" + tag and type(obj) is dict and obj.get("type") == "tag"
            and matches(r"[a-f0-9]{40}", obj.get("sha")), "需要精确附注标签。")
    annotation = _metadata("/git/tags/" + obj["sha"])
    target = annotation.get("object")
    require(annotation.get("sha") == obj["sha"] and annotation.get("tag") == tag
            and type(target) is dict and target.get("type") == "commit" and matches(r"[0-9a-f]{40}", target.get("sha")),
            "发布标签与独立批准的提交不一致。")
    commit_id = target["sha"]
    commit = _metadata("/git/commits/" + commit_id)
    tree = commit.get("tree")
    require(commit.get("sha") == commit_id and type(tree) is dict and matches(r"[0-9a-f]{40}", tree.get("sha")),
            "提交与批准的 Git tree 不一致。")
    assets = release.get("assets")
    require(type(assets) is list and len(assets) == 4 and all(type(a) is dict for a in assets),
            "正式版需要唯一首装、更新制品、索引和证明。")
    snapshots = [a for a in assets if a.get("name") == name]
    updates = [a for a in assets if matches(SHA + r"\.tar", a.get("name"))]
    require(len(snapshots) == len(updates) == 1, "首装或更新制品缺失或重名。")
    for asset in assets:
        require(asset.get("state") == "uploaded" and number(asset.get("size"), SOURCE_LIMIT)
                and matches("sha256:" + SHA, asset.get("digest"))
                and asset.get("browser_download_url") ==
                f"https://github.com/{REPOSITORY}/releases/download/{tag}/{asset['name']}", "制品身份异常。")
    require(updates[0]["digest"][7:] + ".tar" == updates[0]["name"] and updates[0]["size"] <= 512 * MIB,
            "更新制品名称与摘要不一致。")
    by_name = {a["name"]: a for a in assets}
    require(INDEX in by_name and BUNDLE in by_name and by_name[INDEX]["size"] <= MIB
            and by_name[BUNDLE]["size"] <= 2*MIB, "发布索引或证明缺失或过大。")
    for filename in (INDEX, BUNDLE):
        _download_stable(by_name[filename], tmp / filename)
    raw, proof = (tmp / INDEX).read_bytes(), (tmp / BUNDLE).read_bytes()
    doc = verified_index(policy, raw, proof, expected=(tag[1:], commit_id, tree["sha"]))
    if expected is not None:
        require(expected == (tag[1:], commit_id, tree["sha"]), "并非批准的当前正式版。")
    for item, prefix, src in ((snapshots[0], "source_", doc), (updates[0], "archive_", doc["manifest"])):
        require((item["size"], item["digest"]) == (src[prefix + "size"], "sha256:" + src[prefix + "sha256"]),
                "发行制品与已验索引不符。")
    return doc, raw, proof, snapshots[0], updates[0]


@contextmanager
def _asset_stream(asset):
    def save(reply):
        if reply.status in (403, 429):
            raise Throttled(reply)
        lengths = reply.headers.get_all("Content-Length", [])
        require(reply.status == 200 and lengths in ([], [str(asset["size"])]), "首装制品下载响应异常。")
        return reply

    with _official("github.com", urlsplit(asset["browser_download_url"]).path) as reply:
        if reply.status != 302:
            yield save(reply)
            return
        links = reply.headers.get_all("Location", [])
        require(len(links) == 1 and 0 < len(links[0]) <= 8192 and "#" not in links[0] and "\\" not in links[0]
                and all(32 < ord(c) < 127 for c in links[0]), "首装制品重定向异常。")
        url = urlsplit(links[0])
        require(url.scheme == "https" and url.netloc == CDN
                and matches(rf"/github-production-release-asset/{REPOSITORY_ID}/[A-Za-z0-9_-]{{1,128}}", url.path),
                "仅允许原仓官方 GitHub 资产域名。")
    with _official(CDN, url.path + ("?" + url.query if url.query else "")) as reply:
        yield save(reply)


def _download_stable(asset, archive):
    with _asset_stream(asset) as stream:
        write_verified(stream, archive, asset["size"], asset["digest"][7:])


def _member(stream, expected, maximum):
    # Parse one fixed-size header, never PAX/long-name/sparse descriptors, links or directories.
    block = stream.read(512)
    require(len(block) == 512 and block[257:265] == tarfile.POSIX_MAGIC, "只接受标准 USTAR 快照。")
    member = tarfile.TarInfo.frombuf(block, encoding="ascii", errors="strict")
    require(member.type == tarfile.REGTYPE and member.name == expected and not member.linkname
            and not member.mode & 0o7111 and number(member.size, maximum, 0),
            "首装快照成员异常、缺失或顺序错误。")
    return member.size


def _padding(stream, size):
    count = -size % 512
    require(stream.read(count) == bytes(count), "首装快照填充异常。")


def acquire_stable(args, tmp):
    current = _metadata("/releases/latest")
    doc, _, _, asset, _ = native_release(args, tmp, current,
                                       expected=(args.version, args.build_commit, args.build_tree))
    archive = tmp / "github-source.tar"
    _download_stable(asset, archive)
    metadata = unpack_stable(args, tmp, doc, archive)
    latest = _metadata("/releases/latest")
    require(latest.get("id") == current["id"] and asset_ids(latest) == asset_ids(current)
            and latest.get("tag_name") == current["tag_name"] and latest.get("immutable") is True
            and latest.get("draft") is False and latest.get("prerelease") is False, "首装期间正式版发生变化。")
    return metadata


def unpack_stable(args, tmp, doc, archive):
    """Content checks only. Caller must first verify the exact index and its provenance."""
    with local_file(archive) as src:
        require(os.fstat(src.fileno()).st_size == doc["source_size"] <= SOURCE_LIMIT
                and hashlib.file_digest(src, "sha256").hexdigest() == doc["source_sha256"], "首装制品与批准索引不匹配。")
    app = tmp / "app"
    with local_file(archive) as stream:
        require(0 < os.fstat(stream.fileno()).st_size <= SOURCE_LIMIT, "正式快照超出大小限制。")
        raw = stream.read(_member(stream, "manifest.json", MIB))
        _padding(stream, len(raw))
        (tmp / "manifest.json").write_bytes(raw)
        metadata = inspect(raw, args.version, datetime.now(timezone.utc), snapshot=args)
        compare_projection(metadata, doc)
        app.mkdir(mode=0o700)
        for name, digest in sorted(metadata["files"].items()):
            expected = metadata["file_sizes"][name]
            size = _member(stream, "files/" + name, expected)
            require(size == expected, "首装快照文件长度与签名不一致。")
            dest = app / name
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_verified(stream, dest, size, digest, member_only=True)
            _padding(stream, size)
        tail = stream.read(10753)
        require(1024 <= len(tail) <= 10752 and len(tail) % 512 == 0 and not tail.strip(b"\0"),
                "首装快照尾部异常。")
    validate_snapshot(app, metadata)
    return metadata


def acquire_snapshot(args, tmp):
    source = physical(args.snapshot)
    require(source != Path("/") and source.is_dir(), "请提供已批准的本机源快照目录。")
    for name, maximum in (("manifest.json", MIB), ("manifest.sig", 64)):
        with snapshot_file(source, name, maximum) as content:
            if name == "manifest.json":
                raw = content.read(maximum + 1)
            else:
                signature = content.read(maximum + 1)
    key = physical(args.key)
    require(not key.is_relative_to(source), "发布公钥必须从独立已批准渠道取得，不可位于待验证快照内。")
    with local_file(key) as stream:
        pem = stream.read(2048)
    verify_signature(raw, signature, pem, args.key_sha256, tmp)
    metadata = inspect(raw, args.version, datetime.now(timezone.utc), snapshot=args)
    app = tmp / "app"
    app.mkdir(mode=0o700)
    for name, digest in metadata["files"].items():
        target = app / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        size = metadata["file_sizes"][name]
        with snapshot_file(source, "files/" + name, size) as stream:
            write_verified(stream, target, size, digest)
    validate_snapshot(app, metadata)
    return metadata


def validate_snapshot(app, metadata):
    validate_magpie_lock(app)
    entry = FrontendEntries()
    with (app / "frontend/dist/index.html").open(encoding="utf-8") as page:
        entry.feed(page.read(MIB + 1))
    require(entry.scripts and all(matches(r"/pivot2/assets/[A-Za-z0-9._/-]+[.]js", name)
                                  and "frontend/dist/" + name.removeprefix("/pivot2/") in metadata["files"]
                                  for name in entry.scripts),
            "缺少同一构建已签的前端入口，不启动占位网页。")
    if metadata["channel"] == "stable":
        def compiled(name):
            path = app / "frontend/dist" / name.removeprefix("/pivot2/")
            require(path.stat().st_size <= 64 * MIB, "前端入口过大。")
            data = path.read_bytes()
            return b"pivotBuild" in data and metadata["build_id"].encode() in data
        require(any(compiled(name) for name in entry.scripts), "实际前端入口未绑定本次正式提交。")
    check_wheels(app)


def magpie(args, app, size):
    # Never silently follow GitHub/CDN redirects, switch mirrors, or network-fetch in offline mode.
    require(args.magpie or not (args.offline or getattr(args, "snapshot", None) or getattr(args, "github_stable", False)),
            "须提供从批准来源独立取得的官方 Magpie 文件 (--magpie)，不自动联网。")
    url = urlsplit(MAGPIE)
    binary = app / "bin/magpie"
    binary.parent.mkdir(mode=0o700)
    with (local_file(args.magpie) if args.magpie else fetch("https://" + url.netloc, url.path)) as stream:
        write_verified(stream, binary, size, MAGPIE_SHA)
    binary.chmod(0o700)


@contextmanager
def regular(path, *, admin=False, maximum=128 * MIB):
    """Walk by directory FD so a symlink cannot substitute a checked parent."""
    path = Path(path)
    require(path.is_absolute() and ".." not in path.parts and path.name, "运行时必须是绝对路径。")
    owners = {0} if admin else {0, os.getuid()}
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, component in enumerate(path.parts[1:], start=1):
            last = index == len(path.parts) - 1
            flags = os.O_RDONLY | os.O_NOFOLLOW | (os.O_NONBLOCK if last else os.O_DIRECTORY)
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            require(info.st_uid in owners and not info.st_mode & 0o022,
                    "运行路径的所有者不可信或对其他账号可写。")
        require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o6000
                and info.st_nlink == 1 and 0 < info.st_size <= maximum, "运行文件不是独立受保护的普通文件。")
        with os.fdopen(os.dup(fd), "rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        os.lseek(fd, 0, os.SEEK_SET)
        yield fd, {"inode": info.st_ino, "size": info.st_size, "sha256": digest}
    finally:
        os.close(fd)


def invoke(fd, exe, args, **kwargs):
    require(os.execve in os.supports_fd and Path("/proc/self/fd").is_dir(),
            "系统无法按已核验的文件描述符启动解释器。")
    return subprocess.run([str(exe), "-I", "-B", *args], executable=f"/proc/self/fd/{fd}",
                          pass_fds=(fd,), **kwargs)


def approved_python(path, expected):
    require(path and matches(SHA, expected), "请指定可信 Python 3.12 绝对路径和独立 SHA-256，不使用 PATH。")
    probe = ("import json,sys,venv,ensurepip; "
             "print(json.dumps([list(sys.version_info[:2]),sys.executable,sys.prefix,sys.base_prefix]))")
    with regular(path) as (fd, binary):
        require(binary["sha256"] == expected, "Python 3.12 与批准的 SHA-256 不符。")
        outcome = invoke(fd, path, ["-c", probe], env=ENV, capture_output=True, timeout=15)
    require(outcome.returncode == 0, "需要完整可信的 Python 3.12、venv 和 pip。")
    version, exe, prefix, base_prefix = json.loads(outcome.stdout)
    require(version == [3, 12] and exe == str(path) and prefix == base_prefix == str(path.parent.parent),
            "需要原生 Python 3.12；拒绝其他版本、转发器或嵌套环境。")
    return {"source": str(path), "base_prefix": base_prefix, "base": binary}


def runtime_seal(base, source):
    target = base / "runtime"
    with regular(target / "bin/python") as (_, binary), regular(target / "pyvenv.cfg", maximum=65536) as (fd, cfg):
        require(binary["sha256"] == source["base"]["sha256"], "私有解释器与批准的基础解释器不一致。")
        rows = [line.split(" = ", 1) for line in os.read(fd, cfg["size"]).decode().splitlines()]
        settings = dict(rows)
        require(len(settings) == len(rows) and settings.get("home") == str(Path(source["source"]).parent)
                and settings.get("include-system-site-packages") == "false"
                and settings.get("executable") == source["source"], "venv 基础路径或系统包隔离不匹配。")
    return dict(source, binary=binary, cfg=cfg, bootstrap=sha(Path(__file__).read_bytes()))


@contextmanager
def approved_runtime(base, seal):
    with regular(seal["source"]) as (_, source), regular(base / "runtime/pyvenv.cfg", maximum=65536) as (_, cfg), \
            regular(base / "runtime/bin/python") as (fd, target):
        require(source == seal["base"] and cfg == seal["cfg"] and target == seal["binary"],
                "解释器或配置已被替换，拒绝使用系统解释器兜底。")
        yield fd


PREFIX_CHECK = """
import sys
from pathlib import Path
base, prefix = sys.argv[1:3]
runtime = Path(base) / 'runtime'
if not (sys.version_info[:2] == (3, 12) and sys.executable == str(runtime / 'bin/python')
        and sys.prefix == str(runtime) and sys.base_prefix == prefix and sys.flags.isolated
        and str(runtime / 'lib/python3.12/site-packages') in sys.path):
    raise SystemExit('运行时身份不一致。')
"""
DISPATCH = PREFIX_CHECK + """
import runpy
script = str(Path(base) / 'app/deploy/cloud_service.py')
sys.argv = [script, *sys.argv[3:]]
runpy.run_path(script, run_name='__main__')
"""


def activate(base, pin, action, *, provisioning=False, managed=None):
    require(os.geteuid() != 0 and matches(SHA, pin) and os.execve in os.supports_fd, "服务身份或完整性参数错误。")
    if not provisioning:
        require(action in ("start", "ready"), "未授权的启动操作。")
        with regular(Path(__file__), admin=True, maximum=MIB) as (_, guard):
            require(guard["sha256"] == sha(Path(__file__).read_bytes()), "启动保护程序不一致。")
    with regular(base / "runtime.seal", maximum=65536) as (fd, info):
        require(info["sha256"] == pin, "服务单元与运行时绑定不一致。")
        seal = json.loads(os.read(fd, info["size"]))
    require(sha(Path(__file__).read_bytes()) == seal["bootstrap"], "请使用本次审核的启动保护程序。")
    python = base / "runtime/bin/python"
    env = dict(ENV, HOME=str(base))
    if "installation_sha256" in seal:
        with regular(base / "installation.json", maximum=65536) as (_, record):
            require(record["sha256"] == seal["installation_sha256"], "受审入站配置已改变。")
        env["PIVOT_REVIEWED_INSTALLATION_SHA256"] = seal["installation_sha256"]
    args = ["-c", DISPATCH, str(base), seal["base_prefix"], action]
    if managed:
        path, expected = managed
        require(not provisioning and matches(SHA, expected), "管理员更新入口未固定。")
        with regular(Path(path), admin=True, maximum=MIB) as (_, record):
            require(record["sha256"] == expected, "管理员更新配置已改变。")
        args.extend(("--web-update", path, expected))
    with approved_runtime(base, seal) as fd:
        if provisioning:
            require(action == "provision", "首次安装阶段不启动正式服务。")
            result = invoke(fd, python, [*args, pin], cwd=base, env=env)
            require(result.returncode == 0, "服务初始化失败。")
        else:
            os.execve(fd, [str(python), "-I", "-B", *args], env)


def check_deps(args, app):
    python = approved_python(args.python, args.python_sha256)
    pg = physical(args.pg_bin)
    for name in ("postgres", "initdb"):
        path = pg / name
        require(path.is_file() and os.access(path, os.X_OK), f"缺少 PostgreSQL 16 的 {name}，请指定 --pg-bin。")
        result = subprocess.run([path, "--version"], capture_output=True, timeout=10, env=ENV)
        require(result.returncode == 0 and result.stdout.startswith(f"{name} (PostgreSQL) 16.".encode()),
                f"需要 PostgreSQL 16 的 {name}，不会修改已有数据库。")
    check_wheels(app)
    return python


def check_wheels(app):
    wheels = app / "wheelhouse"
    lock = wheels / "requirements.txt"
    require(lock.is_file() and lock.stat().st_size <= MIB, "制品缺少已锁定的依赖，不会从 PyPI 临时下载。")
    hashes = []
    for line in lock.read_text(encoding="ascii").splitlines():
        m = re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*==[a-zA-Z0-9.!+_-]+ --hash=sha256:(" + SHA + ")", line)
        require(m, "依赖锁行不是精确版本与唯一 SHA。")
        hashes.append(m[1])
    actual = []
    for wheel in wheels.glob("*.whl"):
        with wheel.open("rb") as stream:
            actual.append(hashlib.file_digest(stream, "sha256").hexdigest())
    require(hashes and sorted(hashes) == sorted(actual), "受信依赖与锁不一致。")


def prepare_runtime(source, base, *, installation_sha256=None):
    venv = base / "runtime"
    wheels = base / "app/wheelhouse"
    env = dict(ENV, HOME=str(base), PIP_CONFIG_FILE=os.devnull)
    options = dict(cwd=base, timeout=300, env=env, capture_output=True)
    with regular(source["source"]) as (fd, verified):
        require(verified == source["base"], "基础解释器在预检后已改变。")
        made = invoke(fd, source["source"], ["-m", "venv", "--copies", venv], **options)
        require(made.returncode == 0, "创建独立 venv 失败。")
    seal = runtime_seal(base, source)
    for args in (
        ["-c", PREFIX_CHECK, str(base), source["base_prefix"]],
        ["-m", "pip", "--isolated", "install", "--disable-pip-version-check", "--no-cache-dir",
         "--no-index", "--no-compile", "--only-binary=:all:", "--require-hashes",
         "--find-links", wheels, "-r", wheels / "requirements.txt"],
        ["-m", "pip", "--isolated", "check"],
        ["-c", PREFIX_CHECK + """
import importlib
for name in ('alembic','anthropic','fastapi','httpx','psycopg','sqlalchemy','uvicorn','websockets','yaml'):
    if not Path(importlib.import_module(name).__file__).resolve().is_relative_to(runtime):
        raise SystemExit('依赖没有从本次 venv 加载。')
""", str(base), source["base_prefix"]],
    ):
        with approved_runtime(base, seal) as fd:
            result = invoke(fd, venv / "bin/python", args, **options)
            require(result.returncode == 0, "隔离运行时或离线依赖安装失败；未启动服务。")
    if installation_sha256 is not None:
        require(matches(SHA, installation_sha256), "缺少管理员待核的入站配置摘要。")
        seal["installation_sha256"] = installation_sha256
    encoded = json.dumps(seal, sort_keys=True, separators=(",", ":")).encode()
    (base / "runtime.seal").write_bytes(encoded)
    return sha(encoded)


def check_host(args):
    if args.mode == "intranet-http":
        try:
            ingress = pwd.getpwuid(args.ingress_uid)
            allowed = os.getegid() in os.getgrouplist(ingress.pw_name, ingress.pw_gid)
        except KeyError:
            allowed = False
        require(allowed, "未发现具有本次套接字隔离组权限的受审专用接入账号。")
    if args.mode in ("cloud", "intranet-http"):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError:
            raise Blocked("内网模式需要受保护的 Unix 套接字，当前主机不支持；不会改用可远程访问的 TCP。") from None
    require(Path("/run/systemd/system").is_dir(), "未检测到运行中的 systemd，不能保证退出 SSH 后常驻。")
    for port in range(args.port, args.port + 4):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", port))
        except OSError:
            raise Blocked(f"本机端口 {port} 不可用；不会停止现有服务。") from None


def install(args):
    require(sys.platform == "linux" and platform.machine() == "x86_64", "本候选仅支持 Linux x86_64。")
    require(matches(VERSION, args.version), "版本须为三段数字。")
    snapshot = getattr(args, "snapshot", None)
    stable = getattr(args, "github_stable", False)
    intranet = args.mode == "intranet-http"
    require((args.mode != "local") == bool(args.origin),
            "内网模式必须指定受审公司域名；本机模式不可使用域名。")
    require(intranet == bool(snapshot or stable), "公司内网 HTTP 只允许经独立验签的固定源快照。")
    supplied = [getattr(args, k, None) for k in ("build_commit", "build_tree", "bootstrap_sha256", "ingress_uid")]
    if stable:
        require(not args.key and not args.key_sha256 and args.gh and args.trusted_root
                and matches(SHA, args.gh_sha256) and matches(SHA, args.trusted_root_sha256),
                "原生正式版只接受独立核准的 gh 和 Sigstore 信任根。")
    else:
        require(args.key and matches(SHA, args.key_sha256)
                and not any(getattr(args, field, None) is not None for field in (
                    "gh", "trusted_root", "gh_sha256", "trusted_root_sha256")), "缺少公钥或混入其他验证模式。")
    if intranet:
        require(all(matches(r"[0-9a-f]{40}", item) for item in supplied[:2])
                and matches(SHA, supplied[2]) and supplied[2] == sha(Path(__file__).read_bytes())
                and number(supplied[3], 2**31 - 1) and supplied[3] != os.geteuid(),
                "缺少独立批准的构建/引导器摘要，或接入 UID 不是专用非零账号。")
    else:
        require(not any(v is not None for v in supplied), "当前模式不可混用内网快照参数。")
    if args.origin:
        authority(args.origin, "http" if intranet else "https")
    if args.source:
        authority(args.source)
    require(args.root.is_absolute() and 10000 <= args.port <= 65532, "请提供绝对安装路径与有效端口。")
    if not args.check:
        require(os.geteuid() != 0, "请切换到独立的非 root 服务账号，不会以 root 启动或修改系统。")
        physical(args.root)
        require(os.getegid() != 0, "请使用独立的非特权服务组。")
        require(matches(r"/[A-Za-z0-9_./-]+", str(args.root)) and args.root != Path("/"),
                "安装路径仅允许字母、数字、点、短线、下划线和斜线。")
        parent = args.root.parent.stat()
        require(parent.st_uid in {0, os.getuid()} and parent.st_mode & 0o022 == 0,
                "安装目录的父目录必须受本账号独占写入保护。")
        require(not args.root.exists(), "目标目录已存在，不能覆盖或重装。请检查现有安装状态。")
    with tempfile.TemporaryDirectory(prefix=".pivot-v1-", dir=None if args.check else args.root.parent) as d:
        tmp = Path(d).resolve()
        print("正在校验首装签名、版本与安装文件…", flush=True)
        if stable:
            metadata = acquire_stable(args, tmp)
        else:
            metadata = acquire_snapshot(args, tmp) if intranet else acquire(args, tmp)
        if args.check:
            if intranet:
                print("固定源码快照、前端和依赖文件已验签；未安装、未启动，也未验证内网入口。")
            else:
                print("私有候选验签与解包通过，未安装或启动；未验证依赖、Magpie 或外网。")
            return
        python = check_deps(args, tmp / "app")
        check_host(args)
        magpie(args, tmp / "app", metadata["magpie_size"])
        if not intranet:
            require(sys.stdin.isatty(), "首次需本人在独立终端设置登录密码，不要发给 AI。")
        # Use the final venv pathname: generated scripts are not relocatable.
        # Exclusively claim a new root; no upgrade, deletion or replacement of an existing installation.
        base = args.root
        base.mkdir(mode=0o700)
        try:
            (tmp / "app").rename(base / "app")
            record = {"mode": args.mode, "origin": args.origin, "version": args.version,
                      "port": args.port, "pg_bin": str(args.pg_bin), "build": metadata["build_id"],
                      "tree": metadata["build_tree"], "sequence": metadata["sequence"]}
            if intranet:
                record.update(ingress_uid=args.ingress_uid, manifest_sha256=sha((tmp / "manifest.json").read_bytes()))
                encoded = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
                (base / "installation.json").write_bytes(encoded)
                pin = prepare_runtime(python, base, installation_sha256=sha(encoded))
            else:
                pin = prepare_runtime(python, base)
                record["archive"] = metadata["archive_sha256"]
                (base / "installation.json").write_text(json.dumps(record))
            records = ("manifest.json", INDEX, BUNDLE) if stable else ("manifest.sig", "manifest.json", "key.der")
            for name in records:
                (tmp / name).rename(base / name)
            activate(base, pin, "provision", provisioning=True)
        except BaseException:
            # No service is started by provision. Quarantine only this newly created directory.
            failed = base.with_name(base.name + ".incomplete-" + os.urandom(6).hex())
            base.rename(failed)
            print(f"本次未完成的安装已隔离至 {failed}，没有修改已有站点。", file=sys.stderr)
            raise
    status = "本机文件与独立实例状态已准备" if intranet else "本机文件与登录凭据已准备"
    print(f"{status}。尚未启动服务或验证内网入口，不会更改现有网关。请审核 {base}/pivot2-v1.service。")


def main():
    if sys.argv[1:2] == ["--service"]:
        try:
            require(len(sys.argv) == 5 or len(sys.argv) == 8 and sys.argv[5] == "--web-update", "启动参数无效。")
            managed = sys.argv[6:] or None
            activate(Path(sys.argv[2]), sys.argv[3], sys.argv[4], managed=managed)
        except (Blocked, OSError, ValueError, TypeError, KeyError):
            print("拒绝启动：服务引导器、运行时校验或权限异常。", file=sys.stderr)
            return 2
    parser = argparse.ArgumentParser(description="Pivot V1 · Linux 首次安装（不修改公司入口）", allow_abbrev=False)
    parser.add_argument("--mode", choices=("intranet-http", "cloud", "local"), required=True,
                        help="intranet-http=已批准主人专用受保护内网；cloud=HTTPS；local=仅同机浏览器。")
    parser.add_argument("--origin")
    parser.add_argument("--version", required=True)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--key-sha256")
    parser.add_argument("--gh", type=Path)
    parser.add_argument("--gh-sha256")
    parser.add_argument("--trusted-root", type=Path)
    parser.add_argument("--trusted-root-sha256")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--source")
    source.add_argument("--offline", type=Path)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--github-stable", action="store_true", help="仅原仓已发布的不可变正式版签名首装快照。")
    parser.add_argument("--build-commit")
    parser.add_argument("--build-tree")
    parser.add_argument("--bootstrap-sha256")
    parser.add_argument("--ingress-uid", type=int)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--python-sha256")
    parser.add_argument("--pg-bin", type=Path, default=Path("/usr/lib/postgresql/16/bin"))
    parser.add_argument("--magpie", type=Path)
    parser.add_argument("--port", type=int, default=18771)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        install(args)
    except Blocked as exc:
        print(f"未启动：{exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        item = Path(exc.filename).name if exc.filename else "文件"
        print(f"未启动：缺少 {item}，请核对已授权的制品来源或本机依赖。", file=sys.stderr)
        return 2
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, RecursionError, AttributeError, OverflowError,
            tarfile.TarError, tarfile.HeaderError, zlib.error, http.client.HTTPException, subprocess.SubprocessError) as exc:
        print(f"未启动：下载、制品或本地环境异常（{type(exc).__name__}）；未改动接入网关。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
