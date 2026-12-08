"""Settings「远程配置说明」: per-class remote prompt content (Magpie, unified model pipeline, no separate /login)."""

from __future__ import annotations

from pivot_app import onboarding


def test_remote_prompt_lists_each_class_with_its_profile_model():
    prompt = onboarding.render_remote_prompt(
        "http://127.0.0.1:8441", "jc_x", ["claude-code", "codex", "pi"],
        {"claude-code": "workbuddy/hy4std", "codex": "workbuddy/hy4flash", "pi": "workbuddy/hy4std"},
    )
    assert "- Claude Code（claude-code）：Magpie 模型 workbuddy/hy4std" in prompt
    assert "- Codex（codex）：Magpie 模型 workbuddy/hy4flash" in prompt
    assert "- Pi（pi）：Magpie 模型 workbuddy/hy4std" in prompt
    assert "`magpie codex workbuddy/hy4flash`" in prompt
    assert "`magpie claude workbuddy/hy4std`" in prompt


def test_remote_prompt_single_class_excludes_other_classes():
    prompt = onboarding.render_remote_prompt("http://127.0.0.1:8441", "jc_x", ["pi"])
    assert "Pi（pi）" in prompt and "Claude Code（claude-code）" not in prompt and "Codex（codex）" not in prompt
    assert "--executors pi" in prompt


def test_remote_prompt_requires_magpie_and_forbids_separate_login():
    prompt = onboarding.render_remote_prompt("http://127.0.0.1:8441", "jc_x", ["claude-code"])
    assert "统一" in prompt and "Magpie" in prompt
    assert "不要单独登录" in prompt
    assert "不要执行 /login" in prompt
    assert "magpie finalize" not in prompt
    assert "doctor" not in prompt  # no doctor subcommand exists in pivot_worker
    for bad in ("devcloud", "franklynxu", "qqvip", "T3", "Orca", "Stop"):
        assert bad not in prompt
