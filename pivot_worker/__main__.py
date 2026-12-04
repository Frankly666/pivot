"""`python -m pivot_worker` entry (same as the `pivot-worker` console script)."""

from pivot_worker.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
