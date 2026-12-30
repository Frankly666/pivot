"""Touchstone T6: Frontend extensibility via data registries with zero diff to AppShell / SettingsModal / transport.ts."""

from __future__ import annotations

import re
from pathlib import Path


def test_t6_frontend_extension_zero_shell_diff():
    root = Path(__file__).resolve().parents[2]
    fe_src = root / "frontend" / "src"

    shell_text = (fe_src / "features" / "shell" / "AppShell.tsx").read_text(encoding="utf-8")
    settings_modal_text = (fe_src / "features" / "settings" / "SettingsModal.tsx").read_text(encoding="utf-8")
    transport_text = (fe_src / "lib" / "transport.ts").read_text(encoding="utf-8")

    shell_model_text = (fe_src / "features" / "shell" / "shellModel.ts").read_text(encoding="utf-8")
    # Verify AppShell & SettingsModal read only registries and never import concrete feature panes
    assert "SCREENS" in (shell_text + shell_model_text) and "shellModel" in shell_text and "SettingsPageHost" in (fe_src / "features/shell/MainSurface.tsx").read_text()
    assert "useSettingsPanes" in settings_modal_text
    assert not re.search(r"""from\s+["'][^"']*features/""", shell_text)
    assert not re.search(r"""from\s+["'][^"']*(?:Pane|Panel)["']""", settings_modal_text)
    assert "VITE_PIVOT_API_BASE" in transport_text and "8421" not in transport_text

    # Verify registry-driven lazy loading & unknown artifact fallback
    screens_reg = (fe_src / "registry" / "screens.ts").read_text(encoding="utf-8")
    renderers_reg = (fe_src / "registry" / "renderers.ts").read_text(encoding="utf-8")
    settings_reg = (fe_src / "registry" / "settings.ts").read_text(encoding="utf-8")
    assert "views.screens" in screens_reg and "mount: lazyPreloaded(" in (fe_src / "registry/plugins.ts").read_text() and "resolveArtifactRenderer" in renderers_reg and "SETTINGS_PANES" in settings_reg
    for p in fe_src.rglob("*.ts*"):
        txt = p.read_text(encoding="utf-8")
        assert not re.search(r"\bpivot_(?:ai|loop|ledger|tools|app|worker|im)\b", txt), f"backend import leak in {p}"
