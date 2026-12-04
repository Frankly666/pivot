"""Child environment for an executor subprocess: a whitelist plus what the profile decides (ADR-0005 §5).

The subprocess inherits nothing the operator happens to have exported. Only the names in `KEEP_EXACT` /
`KEEP_PREFIXES` survive; the model line is then set explicitly from the machine's own gateway and the
profile's model, so an operator token, an IDE bridge socket or a nested-session marker never reaches a Job.
"""

from __future__ import annotations

from typing import Mapping

from pivot_worker.config import GATEWAY_TOKEN_PLACEHOLDER

KEEP_EXACT = frozenset({
    "PATH", "HOME", "LANG", "TZ", "TMPDIR", "LD_LIBRARY_PATH",
    "HTTPS_PROXY", "NO_PROXY", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE",
})
KEEP_PREFIXES = ("LC_", "XDG_")
# Everything the host itself adds after the whitelist: one place to answer "what else does a Job see?".
EXPLICIT_NAMES = (
    "CLAUDE_CONFIG_DIR", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "CLAUDE_CODE_MCP_ALLOWLIST_ENV",
    "CLAUDE_CODE_ALWAYS_ENABLE_EFFORT", "CODEX_HOME", "CODEX_API_KEY",
)


def is_kept(name: str) -> bool:
    """True for the only operator variables a Job may inherit (the host's own additions are separate)."""
    return name in KEEP_EXACT or name.startswith(KEEP_PREFIXES)


def _loopback(no_proxy: str) -> str:
    """The Job talks to the machine's own gateway: a proxy must never be asked to reach it."""
    extra = [h for h in ("127.0.0.1", "localhost") if h not in no_proxy.split(",")]
    return ",".join(filter(None, [no_proxy, *extra]))


def build_child_env(
    parent: Mapping[str, str], *, gateway_url: str, gateway_token: str, model: str, config_dir: str,
    effort: str = "", codex_home: str = "",
) -> dict[str, str]:
    """The complete environment of one executor subprocess."""
    env = {k: v for k, v in parent.items() if is_kept(k)}
    if env.get("NO_PROXY"):
        env["NO_PROXY"] = _loopback(env["NO_PROXY"])
    env["CLAUDE_CONFIG_DIR"] = config_dir
    env["ANTHROPIC_BASE_URL"] = gateway_url
    env["ANTHROPIC_AUTH_TOKEN"] = gateway_token or GATEWAY_TOKEN_PLACEHOLDER
    for tier in ("HAIKU", "SONNET", "OPUS", "FABLE"):
        env[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] = model
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env["CLAUDE_CODE_MCP_ALLOWLIST_ENV"] = "1"
    if effort:
        env["CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"] = "1"
    if codex_home:
        env["CODEX_HOME"] = codex_home
        env["CODEX_API_KEY"] = gateway_token or GATEWAY_TOKEN_PLACEHOLDER
    return env


def inherited_names(parent: Mapping[str, str]) -> list[str]:
    return sorted(k for k in parent if is_kept(k))


def stripped_names(parent: Mapping[str, str]) -> list[str]:
    return sorted(k for k in parent if not is_kept(k))
