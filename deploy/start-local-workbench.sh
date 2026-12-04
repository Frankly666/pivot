#!/usr/bin/env bash
# Local, non-production HTTPS hosts for the native Magpie workbench.
# Never puts Magpie credentials in URLs, Pivot2 configuration, or logs.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="${PIVOT2_WORKBENCH_RUNTIME:-$ROOT/.artifacts/workbench-private}"
PIVOT_PORT="${PIVOT2_WORKBENCH_PORT:-3644}"
MAGPIE_PORT="${PIVOT2_MAGPIE_CONSOLE_PORT:-3643}"
PUBLIC_ORIGIN="https://pivot.pivot2.test:${PIVOT_PORT}"
CONSOLE_ORIGIN="https://magpie.pivot2.test:${MAGPIE_PORT}"
mkdir -p "$RUNTIME/tls"
chmod 700 "$RUNTIME" "$RUNTIME/tls"
if [[ ! -s "$RUNTIME/tls/ca.crt" || ! -s "$RUNTIME/tls/ca.key" ]]; then
  openssl req -x509 -newkey rsa:2048 -sha256 -days 30 -nodes \
    -subj '/CN=Pivot2 Local Development CA' \
    -keyout "$RUNTIME/tls/ca.key" -out "$RUNTIME/tls/ca.crt" >/dev/null 2>&1
  chmod 600 "$RUNTIME/tls/ca.key"
fi
cat > "$RUNTIME/tls/server.cnf" <<'EOF'
[req]
distinguished_name = dn
req_extensions = req_ext
prompt = no
[dn]
CN = pivot.pivot2.test
[req_ext]
subjectAltName = @alt_names
[alt_names]
DNS.1 = pivot.pivot2.test
DNS.2 = magpie.pivot2.test
DNS.3 = other.pivot2.test
EOF
openssl req -newkey rsa:2048 -nodes -config "$RUNTIME/tls/server.cnf" \
  -keyout "$RUNTIME/tls/server.key" -out "$RUNTIME/tls/server.csr" >/dev/null 2>&1
openssl x509 -req -in "$RUNTIME/tls/server.csr" -CA "$RUNTIME/tls/ca.crt" \
  -CAkey "$RUNTIME/tls/ca.key" -CAcreateserial -days 30 -sha256 \
  -extensions req_ext -extfile "$RUNTIME/tls/server.cnf" \
  -out "$RUNTIME/tls/server.crt" >/dev/null 2>&1
chmod 600 "$RUNTIME/tls/server.key"
# These test hosts deliberately do not share the production Nginx or Magpie service.
sed \
  -e "s|@RUNTIME@|$RUNTIME|g" \
  -e "s|@ROOT@|$ROOT|g" \
  -e "s|@PIVOT_PORT@|$PIVOT_PORT|g" \
  -e "s|@MAGPIE_PORT@|$MAGPIE_PORT|g" \
  "$ROOT/deploy/magpie-workbench.local.conf" > "$RUNTIME/nginx.conf"
if [[ -f "$RUNTIME/nginx.pid" ]]; then
  existing_pid="$(<"$RUNTIME/nginx.pid")"
  if kill -0 "$existing_pid" 2>/dev/null; then
    if [[ "${1:-}" == "--reload" ]]; then
      nginx -t -c "$RUNTIME/nginx.conf"
      nginx -s reload -c "$RUNTIME/nginx.conf"
      printf 'Local workbench Nginx reloaded.\n'
      exit 0
    fi
    printf 'Local workbench Nginx is already running (PID %s).\n' "$existing_pid"
    exit 0
  fi
fi
nginx -t -c "$RUNTIME/nginx.conf"
nginx -c "$RUNTIME/nginx.conf"
printf 'Pivot2: %s/pivot/\nMagpie: %s/\n' "$PUBLIC_ORIGIN" "$CONSOLE_ORIGIN"
printf 'Use these trusted local origins for the Pivot2 backend:\n'
printf 'PIVOT_PUBLIC_ORIGIN=%s\nPIVOT_MODEL_CONSOLE_URL=%s/\n' "$PUBLIC_ORIGIN" "$CONSOLE_ORIGIN"
printf 'Local CA to trust on the development browser (never install on a production host):\n%s/tls/ca.crt\n' "$RUNTIME"
