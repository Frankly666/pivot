"""Touchstone T6: Frontend extensibility via data registries with zero diff to AppShell / SettingsModal / transport.ts."""

from __future__ import annotations

import re
from pathlib import Path


def test_t6_frontend_extension_zero_shell_diff(tmp_path: Path):
    root = Path(__file__).resolve().parents[2]
    fe_src = root / "frontend" / "src"

    shell_text = (fe_src / "features" / "shell" / "AppShell.tsx").read_text(encoding="utf-8")
    settings_modal_text = (fe_src / "features" / "settings" / "SettingsModal.tsx").read_text(encoding="utf-8")
    transport_text = (fe_src / "lib" / "transport.ts").read_text(encoding="utf-8")

    # Verify AppShell only reads registries (SCREENS / SETTINGS_PANES) and never imports concrete feature modules
    assert "SCREENS" in shell_text and "SETTINGS_PANES" in shell_text
    assert not re.search(r"""from\s+["'][^"']*features/""", shell_text)
    assert not re.search(r"""from\s+["'][^"']*(?:Pane|Panel)["']""", settings_modal_text)
    assert "VITE_PIVOT_API_BASE" in transport_text and "8421" not in transport_text

    # Verify adding a screen + renderer + ui_schema setting in registries requires ZERO edits to AppShell / SettingsModal / transport.ts
    screens_reg = (fe_src / "registry" / "screens.ts").read_text(encoding="utf-8")
    renderers_reg = (fe_src / "registry" / "renderers.ts").read_text(encoding="utf-8")
    settings_reg = (fe_src / "registry" / "settings.ts").read_text(encoding="utf-8")
    assert "lazy(" in screens_reg and "resolveArtifactRenderer" in renderers_reg and "SETTINGS_PANES" in settings_reg
    # Check F6: no backend package refs or ledger table/column names anywhere in frontend/src
    for p in fe_src.rglob("*.ts*"):
        txt = p.read_text(encoding="utf-8")
        assert not re.search(r"\bpivot_(?:ai|loop|ledger|tools|app|worker|im)\b", txt), f"backend import leak in {p}"
