"""Parse owner-supplied inert definitions. No I/O, URL lookup, model, or conversation access."""
import json
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from pivot_app.api.workflow_imports import _unique_fields
from pivot_app.capabilities import SLUG_PATTERN
from pivot_ledger.redact import has_credential
from pivot_ledger.types import canonical_json, sha256_text

MAX_BYTES = 16 * 1024
# Name/description are the only supported SKILL front matter. No YAML directives,
# hooks, commands, scripts, included files or automatic permission declarations.
_FIELD = re.compile(r"(name|description):[ \t]*([^!&*|>{}\[\]#\s].{0,199})")
_SKILL_CONFIG = re.compile(r"\{|(?:command|env|headers|mcpServers|allowed-tools)\s*:", re.I)
_UNSAFE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufeff\u202a-\u202e\u2066-\u2069]"
    r"|(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|口令|密码|密钥|令牌)['\"]?\s*[:=：]"
    r"|(?:^|\n)\s*(?:user|assistant|system|tool|developer|用户|助手|系统|工具)\s*[:：]"
    r"|['\"](?:role|messages)['\"]\s*:|<[/!?a-z]|(?:^|\n)[ \t]*(?:\x60{3}|~{3})"
    r"|[a-z][a-z0-9+.-]{0,14}://[^\s/]*@|(?:bearer|basic)\s+[a-z0-9+._=-]{6,}", re.I)
# Only a fixed endpoint syntax. A hostname is NOT proof of public DNS; MCP
# drafts are never promoted to Worker equipment, even after a successful save.
_ENDPOINT = re.compile(r"https://((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})"
                       r"(?:/(?:[a-z0-9_-]{1,24}/){0,4}[a-z0-9_-]{0,24})?")
_LOCAL = (".localhost", ".local", ".localdomain", ".internal", ".intranet", ".home", ".corp",
          ".lan", ".private", ".test", ".invalid", ".onion", ".arpa", ".nip.io", ".sslip.io")


class DraftRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["skill", "mcp"]
    content: str
    slug: str | None = Field(default=None, pattern=SLUG_PATTERN)
    name: str | None = Field(default=None, min_length=1, max_length=60)


class DraftConfirm(DraftRequest):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: bool


class PublishSkill(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    slug: str = Field(pattern=SLUG_PATTERN)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: bool


class ToolDraft(DraftRequest):
    slug: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=60)
    summary: str
    sha256: str


def _skill(body):
    lines = body.content.strip().splitlines()
    if any(_SKILL_CONFIG.match(line.lstrip()) for line in lines):
        raise ValueError
    fields = {}
    if lines[0].strip() == "---":
        end = lines.index("---", 1)
        for line in lines[1:end]:
            match = _FIELD.fullmatch(line)
            if not match or match[1] in fields:
                raise ValueError
            fields[match[1]] = match[2].strip().strip("'\"")
        lines = lines[end+1:]
    title = next(line.strip().lstrip("#").strip() for line in lines if line.strip())
    name = body.name or fields.get("name") or title[:60]
    slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")[:40].rstrip("-")
    if not re.fullmatch(SLUG_PATTERN, slug):
        slug = "skill-" + sha256_text(body.content)[:12]
    return body.slug or slug, name, fields.get("description") or "只读 Skill"


def _server(body):
    data = json.loads(body.content, object_pairs_hook=_unique_fields)
    if not isinstance(data, dict) or set(data) != {"mcpServers"} or not isinstance(data["mcpServers"], dict):
        raise ValueError
    (slug, server), = data["mcpServers"].items()
    if (not isinstance(server, dict) or set(server) - {"type", "url"} or server.get("type", "http") != "http"
            or (body.slug and body.slug != slug)):
        raise ValueError
    match = _ENDPOINT.fullmatch(server.get("url", ""))
    if not match or len(match[1]) > 253 or match[1].endswith(_LOCAL):
        raise ValueError
    return slug, body.name or slug, "HTTPS MCP · 仅保存声明，不连接"


def parse_draft(body: DraftRequest) -> ToolDraft:
    try:
        if len(body.content.encode()) > MAX_BYTES:
            raise HTTPException(413, "单个草稿不能超过 16 KiB。")
        if any(_UNSAFE.search(v) or has_credential(v) for v in (body.content, body.name or "", body.slug or "")):
            raise ValueError
        slug, name, summary = _skill(body) if body.kind == "skill" else _server(body)
        if not name.strip() or "\n" in name or "\r" in name or has_credential(slug):
            raise ValueError
        result = dict(kind=body.kind, content=body.content, slug=slug, name=name, summary=summary)
        return ToolDraft(**result, sha256=sha256_text(canonical_json(result)))
    except (ValueError, TypeError, RecursionError, StopIteration, IndexError):
        detail = ("仅接受不含凭据或对话记录的 Markdown；文件头仅支持 name、description。"
                  if body.kind == "skill" else "仅支持一个 HTTPS mcpServers 声明，不含本地地址、命令、请求头或凭据。")
        raise HTTPException(422, detail) from None
