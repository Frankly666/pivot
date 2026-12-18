from pivot_app.api.git_line_counts import MAX_FILE_CELLS, count_lines


def test_counts_ordinary_lines_blank_unicode_and_empty_sides():
    cases = [
        (None, "", 0, 0), (None, "\nnew\n", 2, 0), ("old\n\n", None, 0, 2),
        ("中\nrepeated\nrepeated\n", "中\nrepeated\nnew\nlast\n", 2, 1),
        ("first\nold\nend\n", "first\nnew\nend\n", 1, 1),
    ]
    for before, after, added, deleted in cases:
        assert count_lines(before, after, MAX_FILE_CELLS)[0] == {"added": added, "deleted": deleted}


def test_unknown_counts_are_absent_and_do_not_spend_the_work_budget():
    assert count_lines("before\r\n", "after\r\n", MAX_FILE_CELLS) == (None, 0)
    assert count_lines("a\nb\n", "c\nd\n", 3) == (None, 0)
    assert count_lines("a\nb\n", "c\nd\n", 4) == ({"added": 2, "deleted": 2}, 4)
    assert count_lines("a\n" * 400, "z\n" * 400, MAX_FILE_CELLS * 2) == (None, 0)
