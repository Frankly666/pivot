from pivot_ledger.views import event_diff_fields
from pivot_app.api.user import EventView

def test_event_diff_fields_structured():
    assert event_diff_fields({"path": "src/app.ts", "additions": 12, "deletions": 3}) == {"path": "src/app.ts", "additions": 12, "deletions": 3}

def test_event_diff_fields_honesty():
    assert event_diff_fields({"changed_files": 4}) == {"path": None, "additions": None, "deletions": None}
    assert event_diff_fields({"file_path": " a.py "})["path"] == "a.py"

def test_event_view_optional_diff():
    v = EventView(id="e", kind="k", summary="s", actor="a", occurred_at="t", path="src/x.ts", additions=5, deletions=1)
    assert v.model_dump()["additions"] == 5
    bare = EventView(id="e", kind="k", summary="s", actor="a", occurred_at="t")
    assert bare.path is None
