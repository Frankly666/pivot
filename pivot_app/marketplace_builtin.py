"""Registry v1 categories and identity for locally supplied plugin skills."""
from __future__ import annotations

from typing import Any

BUILTIN_CATALOG_ID = "pivot-official"
BUILTIN_CATALOG_NAME = "Pivot 精选官方目录"

MARKETPLACE_CATEGORIES: tuple[dict[str, str], ...] = (
    {"id": "coding", "label": "研发编码"},
    {"id": "ops", "label": "运维诊断"},
    {"id": "office", "label": "办公文档"},
    {"id": "integration", "label": "外部集成"},
    {"id": "data", "label": "数据分析"},
    {"id": "design", "label": "设计交互"},
    {"id": "builtin", "label": "内置能力"},
)

BUILTIN_MARKETPLACE_ITEMS: tuple[dict[str, Any], ...] = ()
