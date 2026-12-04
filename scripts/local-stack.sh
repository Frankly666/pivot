#!/usr/bin/env bash
# Pivot2 local resident stack: the 8441 control plane and the real readonly Worker, both run from the MAIN tree.
#
#   local-stack.sh up      harvest the model/console + Magpie env from the 8441 process that is running now
#                          (once, into ~/.config/pivot2/local-stack.env), then start 8441 + Worker from the main tree
#   local-stack.sh down    stop only the process groups recorded in the pid files
#   local-stack.sh status  show both PIDs, /api/health and the Worker last_seen_at
#
# Never touches 8421, nginx, the old repo or the production Magpie config. Token values are never printed.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN_DIR="$ROOT/.artifacts/local-stack"
LOG_DIR="$RUN_DIR"
CFG_DIR="${HOME}/.config/pivot2"
ENV_FILE="$CFG_DIR/local-stack.env"
ADMIN_TOKEN_FILE="$CFG_DIR/admin-token"
WORKER_TOML="$ROOT/.artifacts/m1/worker-8441/pivot2.toml"
PGDATA="$ROOT/.artifacts/pgdata_dev"
PORT=8441
SERVER_PID_FILE="$RUN_DIR/8441.pid"
WORKER_PID_FILE="$RUN_DIR/worker.pid"
BASE="http://127.0.0.1:${PORT}"

log() { echo "[$(date -Is)] $*"; }
die() { echo "local-stack: $*" >&2; exit 1; }

listener_pid() {
  ss -ltnp 2>/dev/null | grep ":${PORT} " | sed -E 's/.*pid=([0-9]+).*/\1/' | sort -u | head -1
}

alive() { [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; }

pid_from_file() {
  local f="$1"
  [ -f "$f" ] || return 1
  local p
  p="$(cat "$f" 2>/dev/null || true)"
  [ -n "$p" ] || return 1
  echo "$p"
}

ensure_dirs() {
  mkdir -p "$RUN_DIR" "$CFG_DIR"
  chmod 700 "$CFG_DIR"
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/pivot2-runtime}"
  mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
}

# Read the env of the 8441 process that is running right now. Only these names are copied; values stay on disk.
harvest_env() {
  local pid tmp
  pid="$(listener_pid || true)"
  [ -n "$pid" ] || return 1
  [ -r "/proc/${pid}/environ" ] || return 1
  tmp="${ENV_FILE}.tmp"
  if ! tr '\0' '\n' < "/proc/${pid}/environ" \
      | grep -E '^(PIVOT_MODEL_CONSOLE_[A-Z_]*|PIVOT_MAGPIE_URL|PIVOT_MAGPIE_TOKEN)=' > "$tmp"; then
    rm -f "$tmp"
    return 1
  fi
  chmod 600 "$tmp"
  mv "$tmp" "$ENV_FILE"
  return 0
}

ensure_admin_token() {
  [ -s "$ADMIN_TOKEN_FILE" ] && { chmod 600 "$ADMIN_TOKEN_FILE"; return 0; }
  ( umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$ADMIN_TOKEN_FILE" )
  chmod 600 "$ADMIN_TOKEN_FILE"
  log "generated a new 32-byte admin token at $ADMIN_TOKEN_FILE (value not printed)"
}

load_env() {
  [ -f "$ENV_FILE" ] || die "missing $ENV_FILE (start with a 8441 process running so it can be harvested, then run 'up' again)"
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
  ensure_admin_token
  PIVOT_ADMIN_TOKEN="$(cat "$ADMIN_TOKEN_FILE")"
  export PIVOT_ADMIN_TOKEN
}

start_one() {
  local name="$1" pidfile="$2" logfile="$3"
  shift 3
  setsid nohup "$@" >> "$logfile" 2>&1 < /dev/null &
  local pid=$!
  echo "$pid" > "$pidfile"
  log "started $name pid=$pid log=$logfile"
}

cmd_up() {
  ensure_dirs

  local cur
  cur="$(listener_pid || true)"
  local mine
  mine="$(pid_from_file "$SERVER_PID_FILE" || true)"
  if alive "$mine"; then
    die "8441 already managed by this script (pid $mine); use 'status' or 'down' first"
  fi

  if [ ! -f "$ENV_FILE" ]; then
    if harvest_env; then
      log "harvested the console/Magpie env from the running 8441 process into $ENV_FILE (0600, values not printed)"
      # A first run is only a harvest: the port is still owned by the old process.
      if [ -n "$cur" ]; then
        log "8441 is still served by pid $cur; stop it, then run 'up' again"
        return 0
      fi
    else
      die "no $ENV_FILE and no running 8441 process to harvest it from"
    fi
  fi

  if [ -n "$cur" ]; then
    die "port $PORT is held by pid $cur, which this script did not start; stop it first"
  fi

  load_env
  [ -f "$WORKER_TOML" ] || die "worker config missing: $WORKER_TOML"

  start_one "8441" "$SERVER_PID_FILE" "$LOG_DIR/8441.log" \
    env PYTHONPATH="$ROOT" \
    "$ROOT/.venv/bin/python" -u "$ROOT/scripts/dev_server.py" --pgdata "$PGDATA" --port "$PORT"

  local i
  for i in $(seq 1 100); do
    curl -fsS -m 1 "$BASE/api/health" >/dev/null 2>&1 && break
    sleep 0.2
  done
  curl -fsS -m 3 "$BASE/api/health" >/dev/null 2>&1 || die "8441 did not become healthy; see $LOG_DIR/8441.log"

  start_one "worker" "$WORKER_PID_FILE" "$LOG_DIR/worker.log" \
    env PYTHONPATH="$ROOT" \
    "$ROOT/.venv/bin/python" -u -m pivot_worker run --config "$WORKER_TOML"

  sleep 2
  cmd_status
}

cmd_down() {
  local f pid
  for f in "$WORKER_PID_FILE" "$SERVER_PID_FILE"; do
    pid="$(pid_from_file "$f" || true)"
    if alive "$pid"; then
      log "stopping process group $pid (from $f)"
      kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
      local i
      for i in $(seq 1 50); do
        alive "$pid" || break
        sleep 0.2
      done
      if alive "$pid"; then
        log "group $pid did not exit on TERM; sending KILL"
        kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null
      fi
    else
      log "no live process for $f"
    fi
    rm -f "$f"
  done
}

cmd_status() {
  local sp wp
  sp="$(pid_from_file "$SERVER_PID_FILE" || true)"
  wp="$(pid_from_file "$WORKER_PID_FILE" || true)"
  if alive "$sp"; then echo "8441    pid=$sp alive"; else echo "8441    pid=${sp:-none} NOT running"; fi
  if alive "$wp"; then echo "worker  pid=$wp alive"; else echo "worker  pid=${wp:-none} NOT running"; fi
  local health
  health="$(curl -fsS -m 3 "$BASE/api/health" 2>/dev/null || echo "")"
  echo "health  ${health:-unreachable}"
  local workers
  workers="$(curl -fsS -m 3 "$BASE/api/v1/user/workers" 2>/dev/null || echo "")"
  if [ -n "$workers" ]; then
    echo "$workers" | "$ROOT/.venv/bin/python" -c '
import json, sys
for w in json.load(sys.stdin):
    print("worker  %s %s last_seen_at=%s revoked=%s paused=%s" % (w["id"], w["name"], w.get("last_seen_at"), w.get("revoked"), w.get("paused")))
' 2>/dev/null || echo "workers projection unreadable"
  else
    echo "workers projection unreachable"
  fi
}

case "${1:-}" in
  up)     cmd_up ;;
  down)   cmd_down ;;
  status) cmd_status ;;
  *)      echo "usage: scripts/local-stack.sh up|down|status" >&2; exit 2 ;;
esac
