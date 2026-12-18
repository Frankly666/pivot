"""Bounded line counts for already accepted, owner-scoped Git evidence."""
from __future__ import annotations

MAX_COUNT_INPUT = 128 * 1024
MAX_COUNT_PAIRS = 64
MAX_FILE_CELLS = 64_000
MAX_LIST_CELLS = 192_000


def count_lines(before: str | None, after: str | None, budget: int):
    """Return exact insert/delete counts for supported line text, and cells used."""
    old, new = before or "", after or ""
    # Do not guess how the renderer will match uncommon or mixed newline styles.
    if "\r" in old or "\r" in new:
        return None, 0

    def lines(text):
        parts = text.split("\n")
        return [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])

    left, right = lines(old), lines(new)
    # Drop equal ends without changing the shortest insertion/deletion script.
    lo, hi_left, hi_right = 0, len(left), len(right)
    while lo < min(hi_left, hi_right) and left[lo] == right[lo]:
        lo += 1
    while hi_left > lo and hi_right > lo and left[hi_left - 1] == right[hi_right - 1]:
        hi_left -= 1
        hi_right -= 1
    added, deleted = hi_right - lo, hi_left - lo
    cells = added * deleted
    if cells > min(budget, MAX_FILE_CELLS):
        return None, 0
    if cells == 0:
        return {"added": added, "deleted": deleted}, 0

    # Intern lines once so the bounded DP compares integers instead of repeatedly
    # comparing potentially long strings. Keep only the shorter side in memory.
    ids: dict[str, int] = {}
    a = [ids.setdefault(line, len(ids)) for line in left[lo:hi_left]]
    b = [ids.setdefault(line, len(ids)) for line in right[lo:hi_right]]
    if len(a) < len(b):
        a, b = b, a
    row = [0] * (len(b) + 1)
    for x in a:
        diag = 0
        for j, y in enumerate(b, 1):
            above = row[j]
            row[j] = diag + 1 if x == y else max(above, row[j - 1])
            diag = above
    return {"added": added - row[-1], "deleted": deleted - row[-1]}, cells
