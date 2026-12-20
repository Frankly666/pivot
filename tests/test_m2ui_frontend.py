"""m2-ui: frontend lane guards beyond touchstone T6.

Read-only assertions over frontend/src: the shell stays registry-driven, the network boundary stays
in transport.ts, card buttons are projected into the generic CardAction shape, and the stream has a
watchdog plus a reconnect path that re-snapshots before re-subscribing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend" / "src"


def read(rel: str) -> str:
    return (FE / rel).read_text(encoding="utf-8")


def test_shell_and_settings_stay_registry_driven() -> None:
    shell = read("features/shell/AppShell.tsx")
    settings = read("features/settings/SettingsModal.tsx")
    assert not re.search(r"""from\s+["'][^"']*features/""", shell)
    assert "SCREENS" in shell and "SettingsPageHost" in read("features/shell/MainSurface.tsx")
    assert "SETTINGS_PANES" in settings
    assert not re.search(r"""from\s+["'][^"']*(?:Pane|Panel)["']""", settings)
    # The offline label and the workbench trigger are asserted by console.test.ts on a props-less render.
    assert "离线 · 无真实数据" in shell or "离线 · 无真实数据" in read("ui/ConsoleTopbar.tsx")
    assert "Magpie 官方工作台" in read("features/shell/MainSurface.tsx")


def test_network_boundary_and_href_resolution() -> None:
    transport = read("lib/transport.ts")
    assert "VITE_PIVOT_API_BASE" in transport
    assert "8421" not in transport
    assert "resolveHref" in transport
    for path in FE.rglob("*.ts*"):
        rel = path.relative_to(FE).as_posix()
        if rel == "lib/transport.ts" or rel.startswith("vendor/"):
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\bfetch\s*\(|\bnew\s+EventSource\b", text), rel
    assert not re.search(r"\b(?:localStorage|sessionStorage)\b", "\n".join(p.read_text(encoding="utf-8") for p in (FE / "features").rglob("*.ts*")))


def test_card_actions_are_generic_and_kind_driven() -> None:
    api = read("contracts/api.ts")
    for name in ("CardAction", "CardActionKind", "CardActionTone", "CardActionInput", "CardActionContext", "CardActionRequest"):
        assert f"interface {name}" in api or f"type {name}" in api, name
    assert re.search(r"actions\?:\s*readonly CardAction\[\]", api)
    projection = read("features/mission/cardActions.ts")
    assert "export function cardActions(" in projection
    bar = read("ui/CardActionBar.tsx")
    # The renderer branches on kind/tone/input/confirm and must not carry decision wording of its own.
    for field in ("action.kind", "action.input", "action.confirm", "action.tone", "action.href"):
        assert field in bar, field
    for word in ("批准", "驳回", "采纳", "返工"):
        assert word not in bar, word
    # ConsoleDispatch keeps its exact method set (console.test.ts builds a noop implementation of it).
    dispatch = re.search(r"export interface ConsoleDispatch \{(.*?)\n\}", read("registry/types.ts"), re.S)
    assert dispatch is not None
    methods = sorted(re.findall(r"readonly (\w+):", dispatch.group(1)))
    assert methods == sorted([
        "sendMessage", "stopTurn", "resolveGate", "cancelItem", "setPaused", "refreshModels",
        "saveModel", "saveUiSetting", "savePreference", "toggleWorker", "setTheme", "retryConnect",
    ])


def test_stream_has_watchdog_and_snapshot_first_reconnect() -> None:
    transport = read("lib/transport.ts")
    assert "STREAM_STALE_MS" in transport
    assert re.search(r"onerror\s*=\s*\(\)\s*=>\s*settle\(", transport)
    shell = read("features/shell/AppShell.tsx")
    assert "reconnectDelay" in shell
    # Every (re)connect fetches the snapshot before opening the stream.
    snapshot_at = shell.index("fetchSnapshot()")
    stream_at = shell.index("openStream(")
    assert snapshot_at < stream_at
    assert "retryConnect" in shell


def test_report_renderer_registered_with_generic_fallback() -> None:
    renderers = read("registry/renderers.ts")
    assert "resolveArtifactRenderer" in renderers
    assert "views.renderers" in renderers
    assert re.search(r"kind: 'report', card: lazy\(.*ReportArtifactCard", read("registry/plugins.ts"))
    assert "GenericArtifactCard" in renderers
    assert (FE / "features/mission/ReportArtifactCard.tsx").is_file()


def test_no_backend_names_or_plugin_names_in_frontend() -> None:
    plugins = {p.name.lower() for p in (ROOT / "plugins").iterdir() if p.is_dir() and not p.name.startswith(".")}
    for path in FE.rglob("*.ts*"):
        text = path.read_text(encoding="utf-8").lower()
        rel = path.relative_to(FE).as_posix()
        assert not re.search(r"\bpivot_(?:ai|loop|ledger|tools|app|worker|im)\b", text), rel
        if rel.startswith("vendor/"):
            continue
        for name in plugins:
            assert not re.search(rf"\b{re.escape(name)}\b", text), f"{rel}: {name}"


def test_report_registry_pins_only_builtin_readonly_identity_and_skill_digest() -> None:
    folder = ROOT / "plugins" / "research"
    manifest = yaml.safe_load((folder / "plugin.yaml").read_text(encoding="utf-8"))
    assert manifest["name"] == folder.name
    assert manifest["access"] == "readonly" and "report" in manifest["outputs"]
    (skill,) = manifest["skills"]
    content = (folder / "skills" / skill / "SKILL.md").read_bytes()
    assert json.loads(read("registry/builtin-report.json")) == {
        "name": folder.name,
        "skillSlug": f"{folder.name}--{skill}",
        "skillSha256": hashlib.sha256(content).hexdigest(),
    }
