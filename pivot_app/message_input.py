"""Resolve explicit per-message context and actual private attachment content."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pivot_app.attachments import AttachmentStore
from pivot_app.model_catalog import ModelCatalog, selected_model
from pivot_ledger import Ledger, LedgerError


@dataclass(frozen=True)
class MessageContent:
    blocks: list[dict[str, Any]]
    task_ref: str | None
    handles: tuple[str, ...]


def handles_from_message(message) -> tuple[str, ...]:
    return tuple(str(item["handle"]) for block in message.blocks if block.get("kind") == "attachments" for item in block.get("items", []))


def target_summary(ledger: Ledger, message) -> str:
    target = next((str(block["task_id"]) for block in message.blocks if block.get("kind") == "task_ref"), None)
    if not target:
        return ""
    with ledger.readonly() as db:
        from pivot_ledger import schema as S
        task = db.get(S.Task, target)
        if task is None or task.session_id != message.session_id:
            raise LedgerError("invalid_task_ref", "目标任务不存在或已无权访问。", status=404)
        return f"\n\n## 本回合明确引用任务\nID: {task.id}\n状态: {task.state}\n目标: {task.goal}\n结果: {task.latest_result or '(无)'}\n阻塞: {task.blocker or '(无)'}\n下一步: {task.next_action or '(无)'}\n仅当用户明确要求原卡续作或补充时设置 continue_task={task.id}；仅询问结果不得重跑。"


def load_message_content(ledger: Ledger, settings, message, prompt: str, catalog: ModelCatalog | None = None) -> MessageContent:
    handles = handles_from_message(message)
    store = AttachmentStore(ledger, settings)
    blocks = store.model_content(list(handles), message.session_id) if handles else []
    if handles:
        total = sum(store.ledger.attachment_meta(handle, session_id=message.session_id)["size"] for handle in handles)
        if total > 8 * 1024 * 1024:
            raise LedgerError("attachment_budget", "本消息附件合计超过 8 MiB。", status=422)
        images = any(block["type"] == "image" for block in blocks)
        model = next((str(block["id"]) for block in message.blocks if block.get("kind") == "model"), None) or selected_model(ledger, settings)
        capability = catalog.capability(model) if catalog else None
        if images and (capability is None or not capability.image_input):
            raise LedgerError("image_not_supported", "当前主脑模型尚未验证图像输入能力；请先在模型设置中刷新目录或改用文本资料。", status=422)
        if capability and capability.max_input_tokens is not None:
            # Conservative lower-bound rejection: never claim that an over-limit request fits.
            if (len(prompt) + sum(len(str(block.get("text", ""))) for block in blocks)) // 4 + total // 1000 > capability.max_input_tokens:
                raise LedgerError("input_budget", "本回合文本、附件与投影超过模型声明的输入预算；未截断或丢弃资料。", status=422)
    return MessageContent(blocks=blocks, task_ref=next((str(block["task_id"]) for block in message.blocks if block.get("kind") == "task_ref"), None), handles=handles)
