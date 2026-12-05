#!/usr/bin/env bash
# Pivot2 Worker bootstrap: download the pivot_worker package, verify its sha256, run setup, run doctor.
# Local and remote machines run the very same command (ADR-0005 §2.6). Standard library only: python3 + curl + tar.
#
#   curl -fsSL {server}/api/v1/user/worker-bootstrap.sh | bash -s -- --server {server} --join-code {code} --executors claude-code
#
# The control plane renders this file with PKG_SHA256 and PKG_URL filled in; the placeholders below are for local
# testing, where --package <file> replaces the download. Never skip the checksum: a mismatch stops everything.
set -euo pipefail

PKG_SHA256="@PKG_SHA256@"
PKG_URL="@PKG_URL@"
SERVER="" JOIN_CODE="" EXECUTORS="claude-code" PACKAGE="" HOME_DIR="${HOME}/.config/pivot2/worker" GATEWAY_URL="http://127.0.0.1:3425" NAME="$(hostname 2>/dev/null || echo worker)"

die() { echo "bootstrap: $*" >&2; exit 1; }
while [ "$#" -gt 0 ]; do
  case "$1" in
    --server) SERVER="$2"; shift 2 ;;
    --join-code) JOIN_CODE="$2"; shift 2 ;;
    --executors) EXECUTORS="$2"; shift 2 ;;
    --package) PACKAGE="$2"; shift 2 ;;
    --home) HOME_DIR="$2"; shift 2 ;;
    --gateway-url) GATEWAY_URL="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --sha256) PKG_SHA256="$2"; shift 2 ;;
    *) die "unknown argument: $1" ;;
  esac
done
[ -n "$SERVER" ] || die "--server is required"
[ -n "$JOIN_CODE" ] || die "--join-code is required"
command -v python3 >/dev/null || die "python3 is required"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11, 4) else 1)' || die "python >= 3.11.4 is required (tomllib)"
command -v tar >/dev/null || die "tar is required"

BIN_DIR="$HOME_DIR/bin"
mkdir -p "$BIN_DIR"
chmod 700 "$HOME_DIR" "$BIN_DIR"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [ -n "$PACKAGE" ]; then
  [ -f "$PACKAGE" ] || die "package file not found: $PACKAGE"
  cp "$PACKAGE" "$TMP/pkg.tar.gz"
  # A local file replaces the download only when its hash is given explicitly; a rendered script never trusts a path.
  [ -n "$PKG_SHA256" ] && [ "$PKG_SHA256" != "@PKG_SHA256@" ] || die "--sha256 is required with --package"
else
  [ "$PKG_SHA256" != "@PKG_SHA256@" ] || die "this script was not rendered by the control plane (PKG_SHA256 is unset); pass --package and --sha256"
  command -v curl >/dev/null || die "curl is required"
  curl -fsSL -m 120 "$PKG_URL" -o "$TMP/pkg.tar.gz" || die "download failed: $PKG_URL"
fi

GOT="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$TMP/pkg.tar.gz")"
[ "$GOT" = "$PKG_SHA256" ] || die "sha256 mismatch: expected $PKG_SHA256, got $GOT"
echo "bootstrap: sha256 ok $GOT"

rm -rf "$BIN_DIR/pivot_worker"
tar -xzf "$TMP/pkg.tar.gz" -C "$BIN_DIR" --no-same-owner
[ -f "$BIN_DIR/pivot_worker/__main__.py" ] || die "package does not contain pivot_worker/"
PYTHONPATH="$BIN_DIR" python3 -m pivot_worker setup \
  --server "$SERVER" --join-code "$JOIN_CODE" --executors "$EXECUTORS" \
  --gateway-url "$GATEWAY_URL" --name "$NAME" --home "$HOME_DIR"

echo "bootstrap: running doctor"
PYTHONPATH="$BIN_DIR" python3 -m pivot_worker doctor --home "$HOME_DIR"
