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


def test_microkernel_seams_stay_isolated_and_pure():
    """Lock the microkernel dependency invariants so extensions never pollute the kernel."""
    for rel in ('pivot_app/host.py', 'pivot_app/executor_catalog.py', 'pivot_app/ext_sdk.py'):
        mods = set(imports(ast.parse((ROOT / rel).read_text())))
        forbidden = {m for m in mods if m.startswith('pivot_') and not (rel == 'pivot_app/ext_sdk.py' and m == 'pivot_app')}
        assert not forbidden, f'{rel} must not depend on other pivot_* packages'
        assert not {'fastapi', 'sqlalchemy', 'psycopg', 'httpx', 'anthropic'} & mods, rel

    # Core ledger write paths must route domain report/review checks through ReceiptPolicy, not inline imports.
    for rel in ('pivot_ledger/guard.py', 'pivot_ledger/coordination.py'):
        src = (ROOT / rel).read_text()
        assert 'pivot_ledger.release_assessment' not in src, f'{rel} must use ReceiptPolicy seam'
        assert 'pivot_ledger.source_reports' not in src, f'{rel} must use ReceiptPolicy seam'

    # Edge gateway must never reach directly into the ledger or worker runtime.
    for path in (ROOT / 'pivot_cloud').rglob('*.py'):
        mods = set(imports(ast.parse(path.read_text())))
        assert not {'pivot_ledger', 'pivot_worker', 'pivot_app'} & mods, path

    # Core ledger domain files must stay isolated from optional extension storage (pivot_ledger.ext.*).
    core_ledger = ('api.py', 'guard.py', 'coordination.py', 'schema.py', 'views.py',
                   'turn_commit.py', 'policy.py', 'placement.py', 'types.py')
    for rel in core_ledger:
        src = (ROOT / 'pivot_ledger' / rel).read_text()
        assert 'pivot_ledger.ext' not in src and 'from .ext' not in src, rel
        assert 'pivot_ledger.feedback' not in src and 'from .feedback' not in src, rel
        assert 'pivot_ledger.schedules' not in src and 'from .schedules' not in src, rel
