
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ExecutorSpec:
    id: str
    label: str
    short_label: str
    magpie_agent: str
    cli_binary: str
    version_cmd: str
    local_supported: bool = True
    install_script: tuple[str, str] | None = None
    npm_package: str | None = None

    def to_dto(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "magpie_agent": self.magpie_agent,
            "local_supported": self.local_supported,
        }


class ExecutorCatalog:

    def __init__(self, specs: tuple[ExecutorSpec, ...] = ()) -> None:
        self._order: list[str] = []
        self._by_id: dict[str, ExecutorSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: ExecutorSpec) -> None:
        if not spec.id or spec.id in self._by_id:
            raise ValueError(f"duplicate or empty executor class: {spec.id}")
        self._by_id[spec.id] = spec
        self._order.append(spec.id)

    def unregister(self, class_id: str) -> None:
        if class_id in self._by_id:
            del self._by_id[class_id]
            self._order.remove(class_id)

    def get(self, class_id: str) -> ExecutorSpec | None:
        return self._by_id.get(class_id)

    def ids(self) -> tuple[str, ...]:
        return tuple(self._order)

    def local_ids(self) -> tuple[str, ...]:
        return tuple(cid for cid in self._order if self._by_id[cid].local_supported)

    def labels(self) -> dict[str, str]:
        return {cid: self._by_id[cid].label for cid in self._order}

    def short_labels(self) -> dict[str, str]:
        return {cid: self._by_id[cid].short_label for cid in self._order}

    def magpie_agents(self) -> dict[str, str]:
        return {cid: self._by_id[cid].magpie_agent for cid in self._order}

    def cli_binaries(self) -> dict[str, str]:
        return {cid: self._by_id[cid].cli_binary for cid in self._order}

    def version_checks(self) -> dict[str, str]:
        return {cid: self._by_id[cid].version_cmd for cid in self._order}

    def install_scripts(self) -> dict[str, tuple[str, str]]:
        return {cid: spec.install_script for cid in self._order if (spec := self._by_id[cid]).install_script}

    def npm_packages(self) -> dict[str, str]:
        return {cid: spec.npm_package for cid in self._order if (spec := self._by_id[cid]).npm_package}

    def profile_keys(self) -> dict[str, str]:
        return {cid: cid for cid in self._order}


BUILTIN_EXECUTORS: tuple[ExecutorSpec, ...] = (
    ExecutorSpec(
        id="claude-code",
        label="Claude Code",
        short_label="Claude Code",
        magpie_agent="claude",
        cli_binary="claude",
        version_cmd="claude --version",
        install_script=("https://claude.ai/install.sh", "bash"),
    ),
    ExecutorSpec(
        id="codex",
        label="Codex",
        short_label="Codex",
        magpie_agent="codex",
        cli_binary="codex",
        version_cmd="codex --version",
        install_script=("https://chatgpt.com/codex/install.sh", "sh"),
    ),
    ExecutorSpec(
        id="pi",
        label="Pi",
        short_label="Pi",
        magpie_agent="pi",
        cli_binary="pi",
        version_cmd="pi --version",
        npm_package="@earendil-works/pi-coding-agent",
    ),
    ExecutorSpec(
        id="cursor",
        label="Cursor CLI",
        short_label="Cursor",
        magpie_agent="cursor",
        cli_binary="cursor-agent",
        version_cmd="cursor-agent --version",
        install_script=("https://cursor.com/install", "bash"),
    ),
)

ACP_EXECUTORS: tuple[ExecutorSpec, ...] = (
    ExecutorSpec(
        id="gemini",
        label="Gemini CLI",
        short_label="Gemini",
        magpie_agent="gemini",
        cli_binary="gemini",
        version_cmd="gemini --version",
        npm_package="@google/gemini-cli",
    ),
    ExecutorSpec(
        id="opencode",
        label="OpenCode",
        short_label="OpenCode",
        magpie_agent="opencode",
        cli_binary="opencode",
        version_cmd="opencode --version",
        npm_package="opencode-ai",
    ),
    ExecutorSpec(
        id="goose",
        label="Goose",
        short_label="Goose",
        magpie_agent="goose",
        cli_binary="goose",
        version_cmd="goose --version",
    ),
)

DEFAULT_EXECUTORS = ExecutorCatalog(BUILTIN_EXECUTORS)
ACP_CLASSES: tuple[str, ...] = tuple(spec.id for spec in ACP_EXECUTORS)
ALL_EXECUTOR_SPECS: tuple[ExecutorSpec, ...] = BUILTIN_EXECUTORS + ACP_EXECUTORS
ALL_EXECUTOR_IDS: tuple[str, ...] = tuple(spec.id for spec in ALL_EXECUTOR_SPECS)
