#!/bin/sh
set -eu
case "${1:-}" in
    up) action=dev ;;
    down) action=stop ;;
    status) action=doctor ;;
    *) echo 'usage: scripts/local-stack.sh up|down|status' >&2; exit 2 ;;
esac
shift
exec "$(dirname "$0")/../pivot" "$action" "$@"
