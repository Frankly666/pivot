"""The authoring Skill produces a reviewable design, never a registered plugin."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pivot_app.plugin import PluginRegistry, validate_plugin_dir
from pivot_app.plugin_drafts import build_plugin_draft

SKILL = Path(__file__).resolve().parents[1] / "pivot_app/skills/plugin-author/SKILL.md"
SPEC = {"summary": "核对: 按批次 #1", "when_to_use": "核对验收时", "instructions": "对照输入，注明未测项。"}


def test_workflow_preview_is_inert_and_loader_compatible(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    registry = PluginRegistry([tmp_path])
    result = build_plugin_draft("check-batches", SPEC)
    assert build_plugin_draft("check-batches", SPEC) == result
    assert not list(tmp_path.iterdir()) and not registry.names()
    assert set(result["files"]) == {"plugin.yaml", "skills/check-batches/SKILL.md"}
    # Only this test materializes the proposed contents, in an isolated fixture.
    directory = tmp_path / "check-batches"
    for name, text in result["files"].items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    manifest, errors, warnings = validate_plugin_dir(directory, known_executors={"claude-code"})
    assert not errors and not warnings
    assert manifest.summary == SPEC["summary"]
    assert manifest.name == "check-batches" and manifest.skills == ["check-batches"]
    assert manifest.access == "readonly" and manifest.runner.executor == "claude-code"
    assert not manifest.runner.model and not manifest.followups
    assert SPEC["instructions"] in result["files"]["skills/check-batches/SKILL.md"]


def test_author_skill_commands_are_valid():
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    examples = [json.loads(line.removeprefix("/安装 ")) for line in lines if line.startswith("/安装 ")]
    assert len(examples) == 2 and all(example["kind"] == "plugin" for example in examples)
    workflow, panel = [build_plugin_draft(e["name"], e["spec"]) for e in examples]
    assert workflow["target"] == "workflow"
    assert panel == {
        "target": "panel",
        "panel": {"id": "task-count", "title": "任务总数", "binding": "view.items.length"},
    }


@pytest.mark.parametrize("bad_name", ["../test", "test\n", "x", "a" * 41, "Test", None])
def test_invalid_names_rejected(bad_name):
    with pytest.raises(ValueError):
        build_plugin_draft(bad_name, SPEC)


@pytest.mark.parametrize("bad_spec", [
    {}, [], {**SPEC, "access": "external"}, {**SPEC, "runner": {}},
    {**SPEC, "skills": ["../bad"]}, {**SPEC, "enabled": True}, {**SPEC, "target": "script"},
    {**SPEC, "summary": " "}, {**SPEC, "summary": ["title"]}, {**SPEC, "summary": "a" * 41},
    {**SPEC, "when_to_use": "now\naccess: external"}, {**SPEC, "instructions": "password=fake-example"},
    {**SPEC, "instructions": "https://example.invalid/"}, {**SPEC, "instructions": "<b>test</b>"},
    {**SPEC, "instructions": "a" * 1001}, {**SPEC, "instructions": "bad\u202eorder"},
    {"target": "panel", "summary": "test", "metric": "view.messages[0]"},
    {"target": "panel", "summary": "test", "metric": ["workers"]},
    {"target": "panel", "summary": "test", "metric": "workers", "url": "https://example.invalid"},
])
def test_validate_before_generating_anything(bad_spec):
    with pytest.raises(ValueError):
        build_plugin_draft("example", bad_spec)
