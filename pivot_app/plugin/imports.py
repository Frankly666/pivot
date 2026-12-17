"""A private workflow draft is data, not a directory, executable bundle or registry entry."""
from __future__ import annotations

import hashlib
import re
from typing import Any

import yaml
from pydantic import ValidationError

from pivot_app.plugin.loader import PluginManifest, _NAME_RE
from pivot_ledger.redact import has_credential

MAX_MANIFEST_BYTES = 16 * 1024
_REQUIRED = {"apiVersion", "name", "version", "summary", "when_to_use", "access", "runner", "outputs"}
_TEXT = re.compile(r"[\w ,.!?()，。；：、？！（）《》“”‘’·—-]+")
_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")


class _ManifestLoader(yaml.SafeLoader):
    """A small tree only. Reject aliases, custom tags and duplicate keys before validation."""
    depth = 0
    nodes = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        self.nodes += 1
        if self.depth >= 6 or self.nodes > 96 or event.anchor is not None or event.tag is not None:
            raise yaml.YAMLError("unsupported workflow structure")
        self.depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if key.tag != "tag:yaml.org,2002:str" or key.value in seen:
                raise yaml.YAMLError("unsupported or repeated key")
            seen.add(key.value)
        return super().construct_mapping(node, deep=deep)


def _check_fields(m: PluginManifest) -> None:
    if not _REQUIRED.issubset(m.model_fields_set) or m.apiVersion != "pivot.plugin/v1":
        raise ValueError("请按 pivot.plugin/v1 提供名称、版本、摘要、适用场景、权限、输出和执行器。")
    if not _NAME_RE.fullmatch(m.name) or not _VERSION.fullmatch(m.version):
        raise ValueError("名称由 2–40 位小写字母、数字或短横线组成，以字母开头；版本示例为 1.0.0。")
    if m.access != "readonly" or m.outputs != ["report"] or m.ui.renderer not in {"generic", "report"}:
        raise ValueError("仅支持 readonly、单一 report 输出与 generic 或 report 展示。")
    if m.requires not in ([], ["os=linux"]) or m.skills or m.followups or m.coordination.recommend:
        raise ValueError("不支持技能文件、工具推荐或后续跳转；机器要求只支持 os=linux。")
    if m.inputs and (m.inputs != {"goal": {"type": "string", "required": True}}
                     or m.inputs["goal"]["required"] is not True):
        raise ValueError("只接受必填的字符串目标 goal，或不指定输入。")
    if ("executor" not in m.runner.model_fields_set or m.runner.executor != "claude-code"
            or m.runner.model not in {"workbuddy/hy4std", "workbuddy/hy4flash"}):
        raise ValueError("执行器仅支持 claude-code，模型仅支持 workbuddy/hy4std 或 workbuddy/hy4flash。")
    for field in (m.summary, m.when_to_use, m.coordination.prompt or "无"):
        if not field.strip() or not _TEXT.fullmatch(field) or has_credential(field):
            raise ValueError("摘要、场景和协调提示只接受单行简短说明，不要包含地址、脚本或凭据。")


def preview_manifest(source: str) -> dict[str, Any]:
    """Return only validated fields; the digest binds confirmation to the exact UTF-8 source."""
    encoded = source.encode("utf-8")
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise ValueError("工作流清单不能超过 16 KiB。")
    if has_credential(source):
        raise ValueError("请先移除可能的凭据。")
    try:
        data = yaml.load(source, Loader=_ManifestLoader)
        manifest = PluginManifest.model_validate(data, strict=True)
    except (yaml.YAMLError, ValidationError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError("清单格式无效。请检查 YAML、重复键、字段类型及未支持的字段。") from exc
    _check_fields(manifest)
    return {**manifest.model_dump(mode="json"), "executor": manifest.runner.executor,
            "renderer": manifest.ui.renderer, "sha256": hashlib.sha256(encoded).hexdigest()}
