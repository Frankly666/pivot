"""CLI entry for `pivot-plugin validate <dir>`."""

from pivot_app.plugin.loader import validate_cli_main


def main() -> int:
    return validate_cli_main()


if __name__ == "__main__":
    raise SystemExit(main())
