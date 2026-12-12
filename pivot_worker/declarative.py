from pathlib import Path
import tomllib, subprocess, json
from typing import Any, Iterator
from pivot_worker.executors import (ExecutorAdapter, ExecutorCapabilities, ExecutorMeta, ParsedOutput,
    FINAL_KINDS, _as_object, _progress, _terminal, _terminate_proc)

def _toml_receipt(line: str) -> dict[str, Any] | None:
    if not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
    except Exception:
        return None
    if not isinstance(obj, dict) or obj.get("kind") not in FINAL_KINDS:
        return None
    return obj


def load_toml_executor(toml_path: Path) -> ExecutorAdapter:
    """Declarative TOML executor loader (allows adding CLI executors with 0 core code)."""
    cfg = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    caps_raw = cfg.get("capabilities") or []
    caps = ExecutorCapabilities(
        stream="stream" in caps_raw,
        resume="resume" in caps_raw,
        inject="inject" in caps_raw,
        interrupt="interrupt" in caps_raw,
        attachments="attachments" in caps_raw,
    )
    name = str(cfg["name"])
    binary = str(cfg["binary"])

    class _TomlExec:
        def __init__(self) -> None:
            self.name = name

        def probe(self) -> ExecutorMeta:
            return ExecutorMeta(name=name, version="toml-1.0", capabilities=caps)

        def build_cmd(self, job: dict[str, Any], workspace: Path, *, config_dir: Path | None = None, plugin_dir: Path | None = None) -> list[str]:
            tmpl = list(cfg.get("args_template") or ["{goal}"])
            args = [str(a).format(goal=job.get("goal", ""), workspace=str(workspace)) for a in tmpl]
            return [binary, *args]

        def parse(self, lines: Iterator[str]) -> Iterator[ParsedOutput]:
            """Plain lines are progress; only a JSON receipt with a legal final kind terminates."""
            collected: list[str] = []
            for raw in lines:
                s = raw.strip()
                if not s:
                    continue
                receipt = _toml_receipt(s)
                if receipt is None:
                    collected.append(s)
                    yield _progress(s[:180])
                    continue
                summary = str(receipt.get("summary") or "\n".join(collected))[:180]
                yield _terminal(str(receipt["kind"]), summary, receipt.get("question"))
                return

        def cancel(self, proc: subprocess.Popen[str]) -> None:
            _terminate_proc(proc)

    return _TomlExec()
