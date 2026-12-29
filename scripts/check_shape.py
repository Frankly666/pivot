"""Pivot2 极简重构防反弹门禁（05-anti-regrowth-guardrails）。

用法:
  PYTHONPATH=. python scripts/check_shape.py [--report-only] [--strict] [--update-baseline] [--baseline PATH] [--json]
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "scripts" / "shape_baseline.json"
VENDOR_REL = ("frontend", "src", "vendor")


def _is_vendor(path: Path) -> bool:
    parts = path.relative_to(ROOT).parts
    return len(parts) >= 3 and parts[:3] == VENDOR_REL


def _ratchet_key(violation: str) -> str:
    key = re.sub(r":\d+", "", violation)
    if key.startswith("G2: "):
        return " ".join(key.split()[:2])
    if re.match(r"G6(?:/FE)?: .* (?:has|is) \d+ ", key):
        return " ".join(key.split()[:2])
    return key

ALLOWED_IMPORTS: dict[str, set[str]] = {
    "pivot_ai": set(),
    "pivot_loop": set(),
    "pivot_ledger": set(),
    "pivot_tools": {"pivot_loop", "pivot_ledger"},
    "pivot_app": {"pivot_ai", "pivot_loop", "pivot_ledger", "pivot_tools"},
    "pivot_worker": set(),
    "pivot_im": set(),
}

THIRD_PARTY: dict[str, set[str]] = {
    "pivot_ai": {"anthropic"},
    "pivot_loop": set(),
    "pivot_ledger": {"sqlalchemy", "psycopg", "pydantic"},
    "pivot_tools": {"pydantic"},
    "pivot_app": {"fastapi", "uvicorn", "pydantic", "sqlalchemy", "psycopg", "yaml", "pyyaml", "httpx"},
    "pivot_worker": set(),
    "pivot_im": {"httpx", "certifi", "PIL", "qrcode"},
}

BANNED_MOD_WORDS = ("bridge", "compat", "legacy", "shim")
FIXED_BIZ_WORDS = {
    "qqvipbiz",
    "qqvip",
    "devcloud",
    "franklynxu",
    "mac_verify",
    "build_67",
    "remote_67",
    "harmony",
    "bda",
    "bdi",
    "bdh",
}
FE_FORBIDDEN_TABLES = {
    "tasks",
    "events",
    "sessions",
    "gates",
    "jobs",
    "artifacts",
    "workers",
    "messages",
    "settings",
    "latest_result",
    "next_action",
    "fencing_token",
    "lease_token",
}
FE_NET_RE = re.compile(r"\bfetch\s*\(|\bnew\s+EventSource\b")
JS_COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
COLOR_LIT_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\s*\(|\bhsla?\s*\(")
CSS_CLASS_RE = re.compile(r"^\s*\.([A-Za-z_][A-Za-z0-9_-]*)", re.M)
OLD_REPO_RE = re.compile(r"pivot_kernel|pivot_turn|pivot_hooks|pivot_executors|pivot_plugins|pivot_gateway|pivot_api|pivot_worker_sdk|TencentProject/pivot(?!/2)")
PYTEST_BRANCH_RE = re.compile(r"PYTEST_CURRENT_TEST|[\"']pytest[\"']\s+in\s+sys\.modules")
WRITE_SQL_RE = re.compile(r"\bUPDATE\s+tasks\b|\bINSERT\s+INTO\s+events\b|\bupdate\s*\(\s*S?\.?Task\b|\bTasks?\b.*update\(")
HOOK_RE = re.compile(r"\b(?:HookPoint|register_hook|HookBinding)\b")
ENV_VAR_RE = re.compile(r"""os\.(?:getenv|environ\.get)\(\s*["'](PIVOT_[A-Z0-9_]+)["']|os\.environ\[\s*["'](PIVOT_[A-Z0-9_]+)["']""")
ALLOWED_ENV_FILES = {
    "pivot_app/settings.py",
    "pivot_worker/config.py",
    "pivot_im/config.py",
}
MAX_FILE_LINES = 400
MAX_FUNC_LINES = 60
VENDOR_HOSTS = {
    "frontend/src/features/mission/OrcaChatTranscript.tsx",
    "frontend/src/features/mission/OrcaComposer.tsx",
    "frontend/src/features/mission/OrcaMessageRow.tsx",
    "frontend/src/features/mission/OrcaRows.tsx",
    "frontend/src/features/mission/OrcaWorkerDock.tsx",
    "frontend/src/features/mission/OrcaWorkerSheet.tsx",
    "frontend/src/features/mission/TaskGitDiff.tsx",
    "frontend/src/features/mission/XtermHost.tsx",
    "frontend/src/features/mission/orcaChatMessages.ts",
    "frontend/src/features/mission/orcaToolRunSentence.ts",
}
GENERATED_FRONTEND_INPUTS = {
    "frontend/src/styles/tailwind.orca.entry.css",
}


def _non_empty_lines(path: Path) -> int:
    return sum(1 for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip())


def _iter_pkg_py(pkg: str) -> list[Path]:
    base = ROOT / pkg
    if not base.exists():
        return []
    return sorted(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)


def _extract_imports(path: Path, pkg: str) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    rel_parts = list(path.relative_to(ROOT).parts[:-1])
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = rel_parts[: len(rel_parts) - (node.level - 1)]
                mod = ".".join(base + (node.module.split(".") if node.module else []))
            else:
                mod = node.module or ""
            if mod:
                out.append((node.lineno, mod))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "import_module" and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    out.append((node.lineno, arg0.value))
            elif isinstance(node.func, ast.Name) and node.func.id == "__import__" and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    out.append((node.lineno, arg0.value))
        elif isinstance(node, ast.Subscript):
            if isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Attribute):
                if isinstance(node.value.value, ast.Name) and node.value.value.id == "sys" and node.value.attr == "modules":
                    out.append((node.lineno, "__sys_modules_write__"))
    return out


def _biz_words() -> set[str]:
    words = set(FIXED_BIZ_WORDS)
    plugins_dir = ROOT / "plugins"
    if plugins_dir.exists():
        for p in plugins_dir.iterdir():
            if p.is_dir() and not p.name.startswith("."):
                words.add(p.name.lower())
    return words


def check_python(violations: list[str]) -> dict[str, int]:
    stdlib = sys.stdlib_module_names
    pkg_counts: dict[str, int] = {}
    env_names: set[str] = set()
    biz_words = _biz_words()

    # Detect unexpected top-level pivot_* dirs
    for d in sorted(ROOT.glob("pivot_*")):
        if d.is_dir() and d.name not in ALLOWED_IMPORTS:
            violations.append(f"G1: unknown package {d.name} not in ALLOWED_IMPORTS")

    for pkg in ALLOWED_IMPORTS:
        total = 0
        allowed_internal = ALLOWED_IMPORTS[pkg] | {pkg}
        allowed_3p = THIRD_PARTY[pkg]
        for path in _iter_pkg_py(pkg):
            rel = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8")
            lines = _non_empty_lines(path)
            total += lines

            if any(w in rel.lower() for w in BANNED_MOD_WORDS):
                violations.append(f"G1: banned module word in {rel}")
            if OLD_REPO_RE.search(text):
                violations.append(f"G1/K6: old repo reference in {rel}")
            if PYTEST_BRANCH_RE.search(text):
                violations.append(f"G6b: pytest test-branching in {rel}")
            if HOOK_RE.search(text):
                violations.append(f"G3: hook mechanism found in {rel}")
            if lines > MAX_FILE_LINES:
                violations.append(f"G6: {rel} has {lines} non-empty lines (> {MAX_FILE_LINES})")
            if pkg != "pivot_ledger" and WRITE_SQL_RE.search(text):
                violations.append(f"G1b: direct task/event write pattern in {rel}")

            if pkg in {"pivot_ai", "pivot_loop", "pivot_ledger", "pivot_tools", "pivot_app"}:
                low = text.lower()
                for w in sorted(biz_words):
                    if re.search(rf"\b{re.escape(w)}\b", low):
                        violations.append(f"G4: business/plugin word '{w}' in {rel}")

            for m in ENV_VAR_RE.finditer(text):
                var = m.group(1) or m.group(2)
                env_names.add(var)
                if rel not in ALLOWED_ENV_FILES:
                    violations.append(f"G3: env var {var} read outside settings ({rel})")

            tree = ast.parse(text, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    end = getattr(node, "end_lineno", node.lineno)
                    fn_lines = end - node.lineno + 1
                    if fn_lines > MAX_FUNC_LINES:
                        violations.append(f"G6: {rel}:{node.lineno} {node.name}() is {fn_lines} lines (> {MAX_FUNC_LINES})")

            for lineno, mod in _extract_imports(path, pkg):
                if mod == "__sys_modules_write__":
                    violations.append(f"G1: sys.modules write in {rel}:{lineno}")
                    continue
                top = mod.split(".", 1)[0]
                if top in {"__future__", "typing_extensions"} or top in stdlib:
                    continue
                if top in ALLOWED_IMPORTS:
                    if top not in allowed_internal:
                        violations.append(f"G1: {rel}:{lineno} forbidden import {mod} (from {pkg})")
                elif top not in allowed_3p:
                    violations.append(f"G1: {rel}:{lineno} non-whitelisted third-party {mod} (in {pkg})")

        pkg_counts[pkg] = total

    if len(env_names) > 25:
        violations.append(f"G3: env vars count {len(env_names)} > 25 ({sorted(env_names)})")

    # G3b: events.detail forbidden in projection / prompt files
    for rel in ("pivot_ledger/views.py", "pivot_app/prompt.py"):
        p = ROOT / rel
        if p.exists():
            txt = p.read_text(encoding="utf-8")
            if re.search(r"\bdetail\b", txt):
                violations.append(f"G3b: 'detail' referenced in {rel}")

    # G3c: no python files inside plugins/
    plugins_dir = ROOT / "plugins"
    if plugins_dir.exists():
        for py in plugins_dir.rglob("*.py"):
            violations.append(f"G3c: python file inside plugins/: {py.relative_to(ROOT).as_posix()}")

    # G6b: no monkeypatch or private attr writes in tests/
    tests_dir = ROOT / "tests"
    if tests_dir.exists():
        for py in tests_dir.rglob("*.py"):
            rel = py.relative_to(ROOT).as_posix()
            txt = py.read_text(encoding="utf-8")
            if "monkeypatch" in txt:
                violations.append(f"G6b: monkeypatch used in {rel}")

    return pkg_counts


def check_budget(pkg_counts: dict[str, int], violations: list[str]) -> dict[str, int]:
    budget = json.loads((ROOT / "scripts" / "shape_budget.json").read_text(encoding="utf-8"))
    core_total = sum(pkg_counts.get(k, 0) for k in budget["packages"])
    if core_total > budget["core_total"]:
        violations.append(f"G2: core_total {core_total} > {budget['core_total']}")
    for k, limit in budget["packages"].items():
        val = pkg_counts.get(k, 0)
        if val > limit:
            violations.append(f"G2: {k} {val} > {limit}")
    im_val = pkg_counts.get("pivot_im", 0)
    if im_val > budget["optional"]["pivot_im"]:
        violations.append(f"G2: pivot_im {im_val} > {budget['optional']['pivot_im']}")

    tests_total = 0
    if (ROOT / "tests").exists():
        tests_total = sum(_non_empty_lines(p) for p in (ROOT / "tests").rglob("*.py") if "__pycache__" not in p.parts)
    if tests_total > budget["tests_total"]:
        violations.append(f"G2: tests_total {tests_total} > {budget['tests_total']}")

    fe_src = ROOT / "frontend" / "src"
    fe_ts_total = 0
    fe_css_total = 0
    fe_css_files = 0
    if fe_src.exists():
        for p in fe_src.rglob("*"):
            if not p.is_file() or "contracts" in p.parts and p.name == "kernel.ts":
                continue
            if _is_vendor(p):
                continue
            if p.suffix in {".ts", ".tsx"} and not p.name.endswith(".test.ts") and not p.name.endswith(".test.tsx"):
                fe_ts_total += _non_empty_lines(p)
            elif p.suffix == ".css":
                fe_css_total += _non_empty_lines(p)
                fe_css_files += 1
    fe_total = fe_ts_total + fe_css_total
    if fe_total > budget["frontend_src_total"]:
        violations.append(f"G2: frontend_src_total {fe_total} > {budget['frontend_src_total']}")
    if fe_css_total > budget["frontend_css_total"]:
        violations.append(f"G2: frontend_css_total {fe_css_total} > {budget['frontend_css_total']}")
    if fe_css_files > budget["frontend_css_files"]:
        violations.append(f"G2: frontend_css_files {fe_css_files} > {budget['frontend_css_files']}")

    return {
        "core_total": core_total,
        "tests_total": tests_total,
        "frontend_src_total": fe_total,
        "frontend_css_total": fe_css_total,
        "frontend_css_files": fe_css_files,
    }


def check_frontend(violations: list[str]) -> None:
    fe_src = ROOT / "frontend" / "src"
    if not fe_src.exists():
        return
    biz_words = _biz_words()
    all_ts_text = []
    for p in sorted(fe_src.rglob("*")):
        if not p.is_file() or p.suffix not in {".ts", ".tsx"}:
            continue
        if _is_vendor(p):
            continue
        rel = p.relative_to(ROOT).as_posix()
        txt = p.read_text(encoding="utf-8")
        scan_txt = JS_COMMENT_RE.sub("", txt)
        all_ts_text.append(txt)
        lines = _non_empty_lines(p)
        if lines > 300 and p.name != "kernel.ts":
            violations.append(f"G6/FE: {rel} has {lines} lines (> 300)")
        if rel != "frontend/src/lib/transport.ts" and FE_NET_RE.search(JS_COMMENT_RE.sub("", txt)):
            violations.append(f"F1: network call outside transport.ts in {rel}")
        if rel == "frontend/src/features/shell/AppShell.tsx":
            if re.search(r"""from\s+["'][^"']*features/""", txt):
                violations.append("F2: AppShell.tsx imports features/*")
        if rel == "frontend/src/features/settings/SettingsModal.tsx":
            if re.search(r"""from\s+["'][^"']*(?:Pane|Panel)["']""", txt):
                violations.append("F2: SettingsModal.tsx imports concrete pane")
        if rel.startswith("frontend/src/features/") and re.search(r"\b(?:localStorage|sessionStorage)\b", txt):
            violations.append(f"F3: storage access in {rel}")
        if p.suffix == ".tsx" and COLOR_LIT_RE.search(txt):
            violations.append(f"F4: color literal in {rel}")
        if p.suffix in {".ts", ".tsx"}:
            # Strictly forbid SQL/ORM table/column idioms in components/features
            if rel.startswith("frontend/src/features/") and re.search(r"\b(?:fencing_token|lease_token|lease_until|idempotency_key|secret_hash|after_task_id|parent_task_id)\b", txt):
                violations.append(f"F6: ledger column in {rel}")
            if rel.startswith("frontend/src/features/") and re.search(r"\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b", txt):
                violations.append(f"F6: SQL statement in {rel}")
            if re.search(r"\b127\.0\.0\.1:8421\b", txt):
                violations.append(f"F6: hardcoded 8421 port in {rel}")
        if re.search(r"\bpivot_(?:ai|loop|ledger|tools|app|worker|im)\b", txt):
            violations.append(f"F6: backend package ref in {rel}")
        if rel not in VENDOR_HOSTS and re.search(r"(?:from\s+|import\s*)(?:[\"'][^\"']*(?:vendor/orca|@/)[^\"']*[\"'])", scan_txt):
            violations.append(f"V1: new vendor/orca import in {rel}")
        if rel not in {"frontend/src/features/shell/AppShell.tsx", "frontend/src/lib/transport.ts", "frontend/src/entities/conversation/conversationTransport.ts"} \
                and re.search(r"\bnew\s+KernelTransport\s*\(", scan_txt):
            violations.append(f"V2: rogue KernelTransport instantiation in {rel}")
        low = txt.lower()
        for bw in sorted(biz_words):
            if re.search(rf"\b{re.escape(bw)}\b", low):
                violations.append(f"F6: business word '{bw}' in {rel}")

    merged_ts = "\n".join(all_ts_text)
    for css in sorted((fe_src / "styles").glob("*.css")) if (fe_src / "styles").exists() else []:
        rel = css.relative_to(ROOT).as_posix()
        txt = css.read_text(encoding="utf-8")
        if css.name != "tokens.css" and COLOR_LIT_RE.search(txt):
            violations.append(f"F4: color literal outside tokens.css in {rel}")
        if css.name != "tokens.css":
            for cls in sorted(set(CSS_CLASS_RE.findall(txt))):
                if cls not in merged_ts:
                    violations.append(f"F5: unused css class .{cls} in {rel}")

    # G7: dead module check starting from main.tsx
    entry = fe_src / "main.tsx"
    if entry.exists():
        seen: set[Path] = set()
        queue = [entry.resolve()]
        rel_imp_re = re.compile(r"""(?:from\s+|import\s*\(|import\s+)["'](\.(?:[^"']*)|@/(?:[^"']+))["']""")
        css_imp_re = re.compile(r"""@import\s+(?:url\(\s*)?["'](\.[^"']+)["'](?:\s*\))?""")
        while queue:
            cur = queue.pop()
            if cur in seen or not cur.is_file():
                continue
            seen.add(cur)
            if cur.suffix in {".ts", ".tsx"}:
                for spec in rel_imp_re.findall(cur.read_text(encoding="utf-8")):
                    clean_spec = spec.split("?", 1)[0].split("#", 1)[0]
                    # Vite's only checked-in alias points at the Orca renderer
                    # root. Resolve it here so the dead-module audit follows
                    # the same graph as the production bundler.
                    base = ((fe_src / "vendor/orca/src/renderer/src" / clean_spec[2:])
                            if clean_spec.startswith("@/") else (cur.parent / clean_spec)).resolve()
                    for cand in (base, base.with_suffix(".ts"), base.with_suffix(".tsx"), base.with_suffix(".css")):
                        if cand.is_file():
                            queue.append(cand)
            elif cur.suffix == ".css":
                css_text = re.sub(r"/\*.*?\*/", "", cur.read_text(encoding="utf-8"), flags=re.S)
                for spec in css_imp_re.findall(css_text):
                    clean_spec = spec.split("?", 1)[0].split("#", 1)[0]
                    base = (cur.parent / clean_spec).resolve()
                    for cand in (base, base.with_suffix(".css")):
                        if cand.is_file():
                            queue.append(cand)
        for p in sorted(fe_src.rglob("*")):
            # Test modules and declaration files are intentionally entryless.
            # They are compiled by Vitest/TypeScript, so treating them as dead
            # production surfaces creates a false G7 signal without proving a
            # runtime reachability problem.
            if (p.is_file() and p.suffix in {".ts", ".tsx", ".css"}
                    and not _is_vendor(p)
                    and p.relative_to(ROOT).as_posix() not in GENERATED_FRONTEND_INPUTS
                    and not p.name.endswith((".test.ts", ".test.tsx", ".d.ts"))
                    and p.resolve() not in seen):
                violations.append(f"G7: unreachable frontend module {p.relative_to(ROOT).as_posix()}")


def check_concepts(violations: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    if (ROOT / "pivot_ledger" / "schema.py").exists():
        try:
            from pivot_ledger.schema import Base  # type: ignore
            from pivot_ledger.types import AccessEnum, GateKindEnum, JobStateEnum, TaskStateEnum, WorkerEventKind  # type: ignore

            tables = len(Base.metadata.tables)
            out["tables"] = tables
            if tables > 9:
                violations.append(f"G3: tables {tables} > 9")
            folded = [c.name for c in Base.metadata.tables["tasks"].columns if c.name in {"goal", "latest_result", "blocker", "next_action"}]
            out["folded_fields"] = len(folded)
            if len(folded) != 4:
                violations.append(f"G3: folded fields {folded} != 4")
            for name, enum_cls, limit in (
                ("TaskState", TaskStateEnum, 6),
                ("JobState", JobStateEnum, 6),
                ("GateKind", GateKindEnum, 3),
                ("Access", AccessEnum, 3),
                ("WorkerEventKind", WorkerEventKind, 6),
            ):
                cnt = len(list(enum_cls))
                out[name] = cnt
                if cnt > limit:
                    violations.append(f"G3: {name} count {cnt} > {limit}")
        except Exception as exc:
            violations.append(f"G3: failed importing pivot_ledger.schema: {exc}")
    if (ROOT / "pivot_tools" / "lookup.py").exists():
        try:
            from pivot_tools import CORE_TOOLS  # type: ignore

            out["core_tools"] = len(CORE_TOOLS)
            if len(CORE_TOOLS) > 2:
                violations.append(f"G3: CORE_TOOLS {len(CORE_TOOLS)} > 2")
        except Exception as exc:
            violations.append(f"G3: failed importing pivot_tools: {exc}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--strict", action="store_true", help="ignore ratchet baseline and fail on any violation")
    parser.add_argument("--update-baseline", action="store_true", help="write current violations as the ratchet baseline")
    parser.add_argument("--baseline", type=Path, default=BASELINE_PATH)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    violations: list[str] = []
    pkg_counts = check_python(violations)
    budgets = check_budget(pkg_counts, violations)
    check_frontend(violations)
    concepts = check_concepts(violations)

    if args.update_baseline:
        args.baseline.write_text(
            json.dumps(
                {
                    "count": len(violations),
                    "budgets": budgets,
                    "keys": sorted(violations),
                },
                ensure_ascii=False,
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
        print(f"Updated ratchet baseline {args.baseline} ({len(violations)} frozen violations)")
        return 0

    regressions: list[str] = []
    budget_warnings: list[str] = []
    baseline_count: int | None = None
    if not args.strict and args.baseline.is_file():
        frozen = json.loads(args.baseline.read_text(encoding="utf-8"))
        raw_keys = list(frozen.get("keys", ()))
        baseline_count = len(raw_keys)
        baseline_keys = {_ratchet_key(item) for item in raw_keys}
        regressions = [item for item in violations if _ratchet_key(item) not in baseline_keys]
        frozen_budgets = frozen.get("budgets", {})
        for metric, value in budgets.items():
            if metric in frozen_budgets and value > frozen_budgets[metric]:
                budget_warnings.append(f"G2/ratchet: {metric} grew {frozen_budgets[metric]} -> {value}")
        if len(violations) > baseline_count and not regressions:
            regressions = [f"total violations grew: {len(violations)} > {baseline_count}"]

    summary = {
        "packages": pkg_counts,
        "budgets": budgets,
        "concepts": concepts,
        "violations": violations,
        "baseline_count": baseline_count,
        "regressions": regressions,
        "budget_warnings": budget_warnings,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"packages={pkg_counts} budgets={budgets} concepts={concepts}")
        shown = violations if (args.strict or baseline_count is None) else regressions
        for v in shown:
            print(f"VIOLATION: {v}")
        for w in budget_warnings:
            print(f"WARN: {w}")
        if baseline_count is not None and not args.strict:
            print(
                f"shape ratchet: {len(violations)}/{baseline_count} frozen, "
                f"{len(regressions)} new regressions, {len(budget_warnings)} budget warnings"
            )
        else:
            print(f"shape violations: {len(violations)}")
    if args.report_only:
        return 0
    if not args.strict and baseline_count is not None:
        return 0 if not regressions else 1
    return 0 if not violations else 1


if __name__ == "__main__":
    raise SystemExit(main())
