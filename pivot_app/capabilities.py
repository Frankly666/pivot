from __future__ import annotations
import hashlib
import os
import re
from pathlib import Path
from typing import Any, Literal
from pydantic import ConfigDict, Field, ValidationError, create_model, model_validator
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.redact import RedactionError, has_credential, redact_text
from pivot_ledger.types import canonical_json, utcnow
SLUG_PATTERN = r"^[a-z][a-z0-9-]{1,39}$"
MAX_SKILL_BYTES, MAX_SETTING_BYTES = 256 * 1024, 16 * 1024
COMMAND_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}$"
ENV_NAME_PATTERN = r"^[A-Z][A-Z0-9_]{0,63}$"
_CREDENTIAL_IN_URL = re.compile(r"^[a-z][a-z0-9+.-]*://[^/\s@]+@", re.I)
_ASSIGNED_SECRET = re.compile(r"\b(?:[A-Z0-9_]*(?:TOKEN|PASSWORD|PASSWD|SECRET|API_KEY)|token|secret)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}", re.I)
RESERVED_ENV_PREFIXES = ("PIVOT_", "MAGPIE_", "POSTGRES_")
RESERVED_ENV_NAMES = frozenset({"DATABASE_URL", "PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE", "PGOPTIONS", "PGSERVICE"})
Kind = Literal["skill", "mcp", "tool"]
def _clean(value: str, field: str) -> str:
    try:
        return redact_text(value, field=field, max_chars=MAX_SKILL_BYTES)
    except RedactionError as exc:
        raise LedgerError("capability_secret_like", f"{field} 含有疑似凭据或不被允许的内容，已拒绝。", status=422) from exc
def _clean_skill(value: str) -> str:
    if not value.strip() or len(value.encode("utf-8")) > MAX_SKILL_BYTES:
        raise LedgerError("invalid_capability", "SKILL.md 为空或超过 256 KiB。", status=422)
    if has_credential(value) or _ASSIGNED_SECRET.search(value):
        raise LedgerError("capability_secret_like", "SKILL.md 含有疑似凭据，已拒绝。", status=422)
    return value
def _check_args(args: list[str]) -> None:
    if any(len(arg) > 1024 or _CREDENTIAL_IN_URL.search(arg) or _clean(arg, "mcp.args") != arg for arg in args):
        raise ValueError("an argument contains a credential or is too long")
@model_validator(mode="after")
def _mcp_shape(self):
    if self.type == "stdio":
        if not self.command or self.url is not None or self.headers:
            raise ValueError("stdio server needs `command`, and takes no `url`/`headers`")
        _check_args(self.args)
    elif not (self.url or "").startswith("https://") or self.command is not None or self.args or self.env:
        raise ValueError("http server needs an https `url`, and takes no `command`/`args`/`env`")
    if self.url:
        _check_args([self.url])
    for name, value in {**self.env, **self.headers}.items():
        if not re.fullmatch(ENV_NAME_PATTERN, name) or name.startswith(RESERVED_ENV_PREFIXES) or name in RESERVED_ENV_NAMES:
            raise ValueError(f"not an allowed environment variable name: {name}")
        if value:
            raise ValueError(f"a value for {name} is not accepted; give the name only, the value stays on the Worker")
    return self
McpServer = create_model("McpServer", __config__=ConfigDict(extra="forbid"),
                         type=(Literal["stdio", "http"], "stdio"), command=(str | None, Field(default=None, pattern=COMMAND_PATTERN)),
                         args=(list[str], Field(default_factory=list, max_length=32)), env=(dict[str, str], Field(default_factory=dict)),
                         url=(str | None, None), headers=(dict[str, str], Field(default_factory=dict)),
                         __validators__={"shape": _mcp_shape})
@model_validator(mode="after")
def _cap_shape(self):
    invalid = {"skill": self.mcp is not None or self.command is not None or not (self.content or "").strip(),
               "mcp": not self.mcp or set(self.mcp) != {self.slug} or self.content is not None or self.command is not None,
               "tool": not self.command or self.mcp is not None or self.content is not None}
    if invalid[self.kind]:
        raise ValueError({"skill": "a skill needs `content` (the SKILL.md text) and takes no command",
                          "mcp": "an mcp needs `mcp` with exactly one entry keyed by the slug", "tool": "a tool needs `command`"}[self.kind])
    if self.kind == "tool":
        _check_args(self.args)
        if self.usage:
            _clean(self.usage, "tool.usage")
    return self
CapabilityBody = create_model("CapabilityBody", __config__=ConfigDict(extra="forbid"),
                              kind=(Kind, ...), slug=(str, Field(pattern=SLUG_PATTERN)), name=(str, Field(min_length=1, max_length=60)),
                              summary=(str, Field(default="", max_length=200)), category=(str, Field(default="", max_length=40)),
                              access_tier=(Literal["readonly", "worktree", "external"], "readonly"),
                              executors=(list[str], Field(default_factory=lambda: ["claude-code"], max_length=8)),
                              requires=(list[str], Field(default_factory=list, max_length=8)), auto_attach=(bool, True), enabled=(bool, True),
                              content=(str | None, None), mcp=(dict[str, McpServer] | None, None),
                              command=(str | None, Field(default=None, pattern=COMMAND_PATTERN)),
                              args=(list[str], Field(default_factory=list, max_length=32)), usage=(str | None, Field(default=None, max_length=4000)),
                              __validators__={"shape": _cap_shape})
CapabilityPatch = create_model("CapabilityPatch", __config__=ConfigDict(extra="forbid"), enabled=(bool | None, None), auto_attach=(bool | None, None))
def executable(body: CapabilityBody) -> bool:
    return body.kind == "tool" or body.kind == "mcp" and any(s.type == "stdio" for s in (body.mcp or {}).values())
def record_of(body: CapabilityBody) -> dict[str, Any]:
    if any(not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", req) or req.startswith("executor:") for req in body.requires):
        raise LedgerError("invalid_capability", "requires 项无效。", status=422)
    payload = {
        "skill": body.content,
        "mcp": {slug: server.model_dump(mode="json") for slug, server in (body.mcp or {}).items()},
        "tool": {"command": body.command, "args": body.args, "usage": body.usage},
    }[body.kind]
    record = {"kind": body.kind, "slug": body.slug, "name": body.name, "summary": body.summary, "category": body.category,
              "access_tier": body.access_tier, "executors": body.executors, "requires": body.requires,
              "auto_attach": body.auto_attach, "enabled": body.enabled,
              "sha256": hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()}
    if body.kind != "skill":
        record[body.kind] = payload
    for field in ("name", "summary", "category"):
        _clean(record[field], field)
    if len(canonical_json(record).encode("utf-8")) > MAX_SETTING_BYTES:
        raise LedgerError("invalid_capability", "能力定义过大。", status=422)
    return record
def validate(body: dict[str, Any], *, kind: str, slug: str) -> CapabilityBody:
    if not re.fullmatch(SLUG_PATTERN, slug) or kind not in ("skill", "mcp", "tool"):
        raise LedgerError("invalid_capability", "kind 或 slug 无效。", status=422)
    try:
        parsed = CapabilityBody.model_validate({**body, "kind": kind, "slug": slug})
    except ValidationError as exc:
        error = exc.errors()[0]
        raise LedgerError("invalid_capability", f"能力定义无效: {'; '.join(map(str, error['loc']))}: {error['msg']}", status=422) from exc
    return parsed.model_copy(update={"content": _clean_skill(parsed.content or "")}) if kind == "skill" else parsed
class CapabilityStore:
    def __init__(self, ledger: Ledger, settings: AppSettings) -> None:
        self.ledger, self.settings = ledger, settings
        self.root = (settings.artifacts_dir or settings.root_dir / ".artifacts" / "blobs").resolve()
    def _path(self, digest: str) -> Path:
        return self.root / f"{digest}.blob"
    def put(self, text: str) -> str:
        data = text.encode("utf-8")
        digest, path = hashlib.sha256(data).hexdigest(), self._path(hashlib.sha256(data).hexdigest())
        if path.is_file():
            return digest
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = self.root / f".{digest[:16]}.{os.getpid()}.tmp"
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
            path.chmod(0o600)
        except Exception:
            temp.unlink(missing_ok=True)
            raise
        return digest
    def read(self, digest: str) -> bytes:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise LedgerError("not_found", "能力不存在。", status=404)
        path = self._path(digest)
        if path.is_symlink() or not path.is_file():
            raise LedgerError("not_found", "能力正文不存在。", status=404)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise LedgerError("capability_corrupt", "能力正文完整性校验失败。", status=422)
        return data
def install(ledger: Ledger, store: CapabilityStore, kind: str, slug: str, body: dict[str, Any]) -> dict[str, Any]:
    parsed, record = validate(body, kind=kind, slug=slug), None
    record = record_of(parsed)
    if kind == "skill":
        record["sha256"] = store.put(parsed.content or "")
    with ledger.readonly() as db:
        row = db.get(S.Setting, (CAPABILITY_NS, capability_key(kind, slug)))
        kept = {k: row.value[k] for k in ("enabled", "auto_attach") if row and row.value.get(k) is not None}
    stored = {**record, **kept, "source": "user", "updated_at": utcnow().isoformat()}
    ledger.upsert_setting(CAPABILITY_NS, capability_key(kind, slug), stored)
    return stored
def catalog(plugins: Any) -> list[dict[str, Any]]:
    out = []
    for name in sorted(plugins.names()):
        lp = plugins.get(name)
        if lp is None:
            continue
        for skill in lp.manifest.skills:
            text = (lp.root_dir / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            out.append({"kind": "skill", "slug": f"{name}--{skill}", "name": skill, "summary": lp.manifest.summary,
                        "category": "builtin", "access_tier": lp.manifest.access, "source": "builtin",
                        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "content": text})
    return out
