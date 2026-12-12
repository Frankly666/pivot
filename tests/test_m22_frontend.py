"""m2-2: frontend lane guards for "the detail shows the evidence" (read-only assertions over frontend/src).

Covers the constraints the card must not regress: the network boundary stays in transport.ts, the timeline
reads the existing detail endpoint, the inline report goes through the registry and caps at 256 KB, Markdown is
built from React elements (no innerHTML) and only links http(s), colours stay in tokens.css, and the two
wording rules (Chinese access, plugin id not next to the title) hold on both surfaces.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend" / "src"


def read(rel: str) -> str:
    return (FE / rel).read_text(encoding="utf-8")


def test_timeline_reads_the_existing_detail_endpoint_through_transport() -> None:
    transport = read("lib/transport.ts")
    assert "/user/tasks/${encodeURIComponent(taskId)}" in transport
    assert "fetchTaskDetail" in transport
    assert "/user/artifacts/${encodeURIComponent(sha256)}" in transport
    hook = read("features/mission/useTaskEvents.ts")
    assert "transport.fetchTaskDetail" in hook
    timeline = read("features/mission/TaskTimeline.tsx")
    assert "TIMELINE_COLLAPSED = 8" in timeline
    assert "isHeartbeatEvent" in timeline and "sortEvents" in timeline
    # The wall re-reads the open detail from the live row, so an SSE task push refreshes the steps.
    host = read("features/mission/OrcaChatHost.tsx")
    assert "detailKey = selectedItem" in host and "taskId, detailKey, retry" in host
    assert "transport.fetchTaskDetail" in host and "detail?.events" in host
    assert "isHeartbeatEvent" in read("features/mission/taskFlowModel.ts")


def test_inline_report_goes_through_the_registry_and_caps_at_256_kb() -> None:
    renderers = read("registry/renderers.ts")
    assert "views.renderers" in renderers
    assert re.search(r"kind: 'report', card: lazy\(.*ReportArtifactCard", read("registry/plugins.ts"))
    assert "GenericArtifactCard" in renderers
    report = read("features/mission/ReportArtifactCard.tsx")
    assert "REPORT_PREVIEW_BYTES = 256 * 1024" in report
    assert "transport.fetchArtifact" in report
    for state in ("loading", "failed", "ready"):
        assert f"'{state}'" in report
    assert "打开原文" in report
    assert "只显示前 256 KB" in report
    modal = read("features/mission/TaskBrief.tsx")
    assert "resolveArtifactRenderer(file.kind)" in modal
    assert "transport={transport}" in modal


def test_markdown_is_react_elements_and_links_only_http() -> None:
    md = read("lib/markdown.tsx")
    code = re.sub(r"/\*.*?\*/", "", md, flags=re.S)
    assert "dangerouslySetInnerHTML" not in md
    assert "innerHTML" not in code and "outerHTML" not in code
    assert "isSafeLink" in md
    # Only plain http(s) URLs become anchors.
    assert "return /^https?:\\/\\/" in md
    assert 'target="_blank"' in md and 'rel="noreferrer"' in md
    for feature in ("md-list", "md-table", "md-heading", "md-code", "md-inline-code", "md-paragraph"):
        assert feature in md, feature
    assert "const INLINE = " in md and "const FENCE = " in md and "const HEADING = " in md and "const UNORDERED = " in md and "const ORDERED = " in md
    assert "<strong" in md and "<code" in md and "<pre" in md and "<table" in md and "<a key" in md
    # Card summaries stay inline; the detail body and the report use block rendering.
    card = read("features/mission/MissionCard.tsx")
    assert "card__line" in card and "<Markdown" not in card
    assert "<Markdown" in read("features/mission/MissionTaskModal.tsx")
    chat = read("features/mission/OrcaMessageRow.tsx")
    assert "ReactMarkdown" in chat and "isSafeLink(href)" in chat
    assert "img:" in chat and "<img" not in chat
    assert "dangerouslySetInnerHTML" not in chat and "rehypeRaw" not in chat


def test_wording_is_shared_and_chinese() -> None:
    labels = read("lib/labels.ts")
    for word in ("只读", "改代码", "对外发布", "已失败", "已取消", "事件"):
        assert word in labels, word
    card = read("features/mission/MissionCard.tsx")
    modal = read("features/mission/MissionTaskModal.tsx")
    # One source of truth for the state word on both surfaces: neither declares its own table.
    assert "from '../../lib/labels'" in modal
    assert "const STATE_LABELS" not in card and "const STATE_LABELS" not in modal
    assert "const ACCESS_LABELS" not in modal
    # Official E5 head is icon + short state word + P0/P1 + title; plugin id only in the facts row.
    assert "mission-task-meta__plugin" not in modal
    assert "card__head" in card and "card__goal" in card and "card__meta-text" not in card
    assert "accessLabel(item.access)" in modal
    assert "<dt>插件</dt>" in modal


def test_quick_input_id_is_not_followup() -> None:
    actions = read("features/mission/cardActions.ts")
    assert "id: 'quick'" in actions
    assert "id: 'followup'" not in actions
    # `followup` as a kind stays in the contract: it is what a plugin-declared "dispatch a new task" uses.
    assert "'followup'" in read("contracts/api.ts")


def test_narrow_stream_and_magpie_entry() -> None:
    workspace = read("styles/workspace.css")
    assert ".col__scroll" in workspace and "scrollbar-gutter: auto" in workspace
    assert "min-width: 1024px" in workspace and "25cqw" in workspace
    surface = read("features/shell/MainSurface.tsx")
    assert "Magpie 官方工作台" in surface and "onVerifyWorkbench" in surface


def test_colours_stay_in_tokens_and_dev_proxy_serves_both_api_shapes() -> None:
    tokens = read("styles/tokens.css")
    for token in ("--text-muted", "--text-secondary", "--text-placeholder", "--state-archived-ink"):
        assert re.search(rf"{token}:.*var\(--", tokens)
    palette = read("styles/multica-tokens.css")
    assert ".dark {" in palette and palette.count("--mc-foreground:") >= 2
    assert "--danger: var(--state-danger)" in read("styles/workspace.css")
    for path in (FE / "plugins").rglob("*.css"):
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|\bhsla?\s*\(", path.read_text()), path
    vite = (ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert "'/pivot2/api'" in vite and "'/api'" in vite
    assert "path.slice('/pivot2'.length)" in vite
