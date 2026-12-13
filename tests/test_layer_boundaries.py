"""Small, fast architecture checks in addition to the complete shape audit."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            yield (node.module or '').split('.')[0]
        if isinstance(node, ast.Import):
            yield from (name.name.split('.')[0] for name in node.names)


def test_tool_storage_and_control_boundaries():
    for path in (ROOT / 'pivot_tools').rglob('*.py'):
        tree = ast.parse(path.read_text())
        assert not {'sqlalchemy', 'psycopg', 'pivot_app', 'pivot_worker'} & set(imports(tree)), path
        assert not any(isinstance(n, ast.Attribute) and n.attr == '_tx' for n in ast.walk(tree)), path
    for path in (ROOT / 'pivot_ledger').rglob('*.py'):
        assert not {'pivot_app', 'pivot_im', 'pivot_worker', 'pivot_tools'} & set(
            imports(ast.parse(path.read_text()))), path
    probe = ast.parse((ROOT / 'pivot_app/probe.py').read_text())
    assert 'pivot_im' not in set(imports(probe))
    assert not any(isinstance(n, ast.Attribute) and n.attr == '_tx' for n in ast.walk(probe))


def test_worker_protocol_does_not_read_local_configuration():
    tree = ast.parse((ROOT / 'pivot_worker/protocol.py').read_text())
    assert not any(isinstance(n, ast.Attribute) and n.attr in ('getenv', 'environ') for n in ast.walk(tree))
