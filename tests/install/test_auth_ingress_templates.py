"""Ingress templates keep access control in Pivot and suppress native Basic dialogs."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_owner_ingress_does_not_enable_basic_auth():
    text = (ROOT / "deploy/pivot-owner.nginx.conf").read_text()
    assert "auth_basic off;" in text
    assert "auth_basic on;" not in text
    assert "proxy_hide_header WWW-Authenticate;" in text


def test_magpie_proxy_templates_hide_upstream_challenge():
    for name in (
        "integrated.local.conf",
        "magpie-workbench.local.conf",
        "magpie-workbench.example.conf",
        "pivot2-live.inc",
    ):
        text = (ROOT / "deploy" / name).read_text()
        assert "proxy_hide_header WWW-Authenticate;" in text, name
        assert "auth_basic on;" not in text, name


def test_shared_ingress_documents_application_auth_boundary():
    text = (ROOT / "deploy/pivot2-shared-ingress.example.conf").read_text()
    assert "auth_basic off;" in text
    assert "proxy_hide_header WWW-Authenticate;" in text
