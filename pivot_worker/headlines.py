import difflib
from typing import Any

def line_diff_counts(old: str, new: str) -> tuple[int, int]:
    """Honest line-level +N/−M from old→new text (SequenceMatcher opcodes)."""
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    additions = deletions = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old_lines, b=new_lines).get_opcodes():
        if tag == "insert":
            additions += j2 - j1
        elif tag == "delete":
            deletions += i2 - i1
        elif tag == "replace":
            deletions += i2 - i1
            additions += j2 - j1
    return additions, deletions


def tool_diff_fields(name: Any, tool_input: Any) -> dict[str, Any]:
    """Structured path/+N/−M for WorkerEventDetail from Claude/Magpie tool_use input.

    Only emits counts when the tool payload supplies enough text to measure.
    Never invents numbers; never maps changed_files.
    """
    out: dict[str, Any] = {}
    if not isinstance(tool_input, dict):
        return out
    tool = str(name or "").strip()
    path = _tool_argument(tool_input, ("file_path", "path", "notebook_path", "file"))
    if path:
        # Prefer a workspace-relative-looking path when absolute; keep basename+parents short for UI.
        out["path"] = path.replace("\\", "/")
    if tool in {"Edit", "NotebookEdit"}:
        old = tool_input.get("old_string")
        new = tool_input.get("new_string")
        if isinstance(old, str) and isinstance(new, str):
            add, dele = line_diff_counts(old, new)
            out["additions"] = add
            out["deletions"] = dele
        return out
    if tool == "Write":
        content = tool_input.get("content")
        if isinstance(content, str):
            # Write supplies the new file body only — additions are measurable; deletions are unknown.
            lines = content.splitlines() or ([content] if content else [])
            out["additions"] = len(lines)
        return out
    return out


_HEADLINE_MAX = 60
_FILE_TOOLS = {"Read": "读取", "Write": "写入", "Edit": "修改", "NotebookEdit": "修改笔记本"}
_SEARCH_TOOLS = {"Grep": "搜索", "WebSearch": "搜索网络"}
_LIST_TOOLS = {"LS": "列出", "Glob": "查找"}


def _short(text: str, limit: int) -> str:
    """One line, no braces, at most `limit` characters (a trailing `…` marks what was cut)."""
    flat = " ".join(str(text).split()).replace("{", "").replace("}", "")
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _clip_headline(text: str) -> str:
    return _short(text, _HEADLINE_MAX)


def _tool_argument(inp: Any, keys: tuple[str, ...]) -> str:
    """The one human-meaningful argument of a tool call, never the raw JSON of the whole input."""
    if not isinstance(inp, dict):
        return ""
    for key in keys:
        value = inp.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _basename(path: str) -> str:
    name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return name or path


def _tail_path(path: str, limit: int) -> str:
    """The last path segments, so `列出 docs/ 下文件` stays readable for a deep absolute path."""
    parts = [seg for seg in path.replace("\\", "/").split("/") if seg]
    out = ""
    for seg in reversed(parts):
        if len(out) + len(seg) + 1 > limit:
            break
        out = f"{seg}/{out}" if out else seg
    return out or _short(path, limit)


def tool_headline(name: Any, tool_input: Any) -> str:
    """`Read {"file_path": "/x/t6-long.md"}` -> `读取 t6-long.md`; never JSON, never longer than 60 chars."""
    tool = str(name or "?").strip() or "?"
    if tool in _FILE_TOOLS:
        arg = _tool_argument(tool_input, ("file_path", "path", "notebook_path"))
        line = f"{_FILE_TOOLS[tool]} {_basename(arg)}" if arg else _FILE_TOOLS[tool]
    elif tool in _SEARCH_TOOLS:
        arg = _tool_argument(tool_input, ("pattern", "query"))
        line = f'{_SEARCH_TOOLS[tool]} "{_short(arg, 24)}"' if arg else _SEARCH_TOOLS[tool]
    elif tool in _LIST_TOOLS:
        path = _tool_argument(tool_input, ("path",))
        pattern = _tool_argument(tool_input, ("pattern",))
        if path and pattern:
            line = f"{_LIST_TOOLS[tool]} {_tail_path(path, 20)} 下 {_short(pattern, 20)}"
        else:
            arg = path or pattern
            line = f"{_LIST_TOOLS[tool]} {_tail_path(arg, 30)} 下文件" if arg else f"{_LIST_TOOLS[tool]}文件"
    elif tool == "Bash":
        line = "运行命令"
    elif tool == "WebFetch":
        arg = _tool_argument(tool_input, ("url",))
        line = f"抓取网页 {_short(arg, 40)}" if arg else "抓取网页"
    else:
        arg = _tool_argument(tool_input, ("query", "prompt", "description", "command", "path", "url"))
        line = f"调用工具 {tool}" + (f" {_short(arg, 30)}" if arg else "")
    return _clip_headline(line) or "调用工具"
