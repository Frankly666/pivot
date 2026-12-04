#!/usr/bin/env bash
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PY="${ROOT}/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/pivot2-runtime}"
mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"

pass_count=0
results=()

record() {
  local name="$1"
  local ok="$2"
  local detail="${3:-}"
  if [ "$ok" -eq 0 ]; then
    pass_count=$((pass_count + 1))
    results+=("PASS $name${detail:+ ($detail)}")
  else
    results+=("FAIL $name${detail:+ ($detail)}")
  fi
}

# 1. unit: pytest tests excluding acceptance/touchstone (or full unit suite)
if [ -d tests ] && find tests -maxdepth 2 -name 'test_*.py' ! -path 'tests/acceptance/*' ! -path 'tests/touchstone/*' | grep -q .; then
  if PYTHONPATH="$ROOT" "$PY" -m pytest tests --ignore=tests/acceptance --ignore=tests/touchstone -q -p no:warnings; then
    record "unit" 0
  else
    record "unit" 1 "pytest failed"
  fi
else
  record "unit" 1 "no unit tests yet"
fi

# 2. shape: check_shape.py strict mode + ruff
if PYTHONPATH="$ROOT" "$PY" scripts/check_shape.py && "$PY" -m ruff check pivot_* deploy 2>/dev/null && "$PY" -m ruff check --extend-select E9,F821,F841 pivot_* deploy 2>/dev/null; then
  record "shape" 0
else
  record "shape" 1 "shape or ruff violation"
fi

# 3. budget: check_shape budget limits + packages non-empty check for core
if PYTHONPATH="$ROOT" "$PY" scripts/check_shape.py --json | "$PY" -c '
import json, sys
d = json.load(sys.stdin)
v = [x for x in d["violations"] if x.startswith("G2:")]
b = d["budgets"]
core = d["packages"]
required = ("pivot_ai", "pivot_loop", "pivot_ledger", "pivot_tools", "pivot_app", "pivot_worker")
empty = [k for k in required if core.get(k, 0) == 0]
if v or empty or b.get("frontend_src_total", 0) == 0:
    print("budget/completeness:", v, "empty:", empty, "fe:", b.get("frontend_src_total"))
    sys.exit(1)
'; then
  record "budget" 0
else
  record "budget" 1 "budget exceeded or core/frontend incomplete"
fi

# 4. accept: A1-A10 against an explicitly isolated database and simulated server.
# The default gate must not reuse a developer service or touch the real gateway.
BASE_URL=""
if [ -n "${PIVOT2_BASE_URL:-}" ] && [[ "$PIVOT2_BASE_URL" =~ ^https?://(127\.0\.0\.1|localhost)(:[0-9]+)?/?$ ]]; then
  BASE_URL="${PIVOT2_BASE_URL%/}"
elif [ -n "${PIVOT2_BASE_URL:-}" ]; then
  echo "PIVOT2_BASE_URL must be an isolated loopback origin" >&2
  exit 1
fi
ACCEPT_PID=""
ACCEPT_PGDATA="${ROOT}/.artifacts/gate-${$}-pgdata"
ACCEPT_PRIVATE="${ROOT}/.artifacts/gate-${$}-private"
ACCEPT_ARTIFACTS="${ROOT}/.artifacts/gate-${$}-artifacts"
mkdir -p "$ACCEPT_PRIVATE" "$ACCEPT_ARTIFACTS"
chmod 700 "$ACCEPT_PRIVATE" "$ACCEPT_ARTIFACTS"
cleanup_acceptance() {
  if [ -n "$ACCEPT_PID" ]; then
    kill "$ACCEPT_PID" 2>/dev/null || true
    wait "$ACCEPT_PID" 2>/dev/null || true
  fi
  rm -rf "$ACCEPT_PGDATA" "$ACCEPT_PRIVATE" "$ACCEPT_ARTIFACTS"
}
trap cleanup_acceptance EXIT
if [ -z "$BASE_URL" ]; then
  ACCEPT_PORT=$((18000 + ($$ % 10000)))
  ACCEPT_PORT="$(PYTHONPATH="$ROOT" "$PY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
  PYTHONPATH="$ROOT" PIVOT_ROUTER_MODE=simulated PIVOT_MAGPIE_URL=http://127.0.0.1:1 PIVOT_MAGPIE_TOKEN= PIVOT_MODEL_CONSOLE_URL= PIVOT_ATTACHMENTS_DIR="$ACCEPT_PRIVATE" PIVOT_ARTIFACTS_DIR="$ACCEPT_ARTIFACTS" \
    "$PY" scripts/dev_server.py --pgdata "$ACCEPT_PGDATA" --port "$ACCEPT_PORT" \
    > "${ROOT}/.artifacts/gate-${$}-server.log" 2>&1 &
  ACCEPT_PID="$!"
  BASE_URL="http://127.0.0.1:${ACCEPT_PORT}"
  for _ in $(seq 1 100); do
    if curl -fsS -m 1 "$BASE_URL/api/health" >/dev/null 2>&1; then break; fi
    if ! kill -0 "$ACCEPT_PID" 2>/dev/null; then break; fi
    "$PY" -c 'import time; time.sleep(0.1)'
  done
fi
if [ -f tests/acceptance/test_acceptance.py ] && curl -fsS -m 2 "$BASE_URL/api/health" >/dev/null 2>&1; then
  if BASE_URL="$BASE_URL" PYTHONPATH="$ROOT" "$PY" -m pytest tests/acceptance -q -p no:warnings; then
    record "accept" 0 "10/10 on $BASE_URL"
  else
    record "accept" 1 "acceptance failed on $BASE_URL"
  fi
else
  record "accept" 1 "8441 not serving or tests/acceptance missing"
fi

# 5. layer: isolated environment with ONLY pivot_loop installed can import & run a turn
if [ -f pivot_loop/__init__.py ] && [ -f tests/touchstone/test_t4_layer.py ]; then
  if "$PY" -c '
import subprocess, tempfile, shutil, sys
from pathlib import Path
tmp = Path(tempfile.mkdtemp(prefix="pivot_loop_iso_"))
try:
    shutil.copytree("pivot_loop", tmp / "pivot_loop")
    shutil.copytree("tests/touchstone", tmp / "touchstone")
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(tmp)}
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, " + repr(str(tmp)) + "); import pivot_loop; from touchstone.test_t4_layer import run_isolated_smoke; run_isolated_smoke()"], env=env, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        sys.exit(1)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
'; then
    record "layer" 0
  else
    record "layer" 1 "pivot_loop isolated check failed"
  fi
else
  record "layer" 1 "pivot_loop or test_t4_layer missing"
fi

# 6. touch: touchstones T1-T6
if [ -d tests/touchstone ] && find tests/touchstone -name 'test_t*.py' | wc -l | grep -qv '^0$'; then
  if PYTHONPATH="$ROOT" "$PY" -m pytest tests/touchstone -q -p no:warnings; then
    tcount=$(PYTHONPATH="$ROOT" "$PY" -m pytest tests/touchstone --collect-only -q 2>/dev/null | "$PY" -c '
import re, sys
txt = sys.stdin.read()
print(sum(int(m.group(1)) for m in re.finditer(r":\s*(\d+)", txt)))
')
    if [ "$tcount" -ge 6 ]; then
      record "touch" 0 "$tcount tests"
    else
      record "touch" 1 "need T1-T6 (>=6 touchstone tests), got $tcount"
    fi
  else
    record "touch" 1 "touchstone failed"
  fi
else
  record "touch" 1 "touchstone tests missing"
fi

# 7. frontend: build + F1-F6 + G8-T6
if [ -f frontend/package.json ] && [ -d frontend/src ]; then
  if (cd frontend && npm run typecheck >/dev/null && npm test >/dev/null && npm run build >/dev/null) \
     && PYTHONPATH="$ROOT" "$PY" -c '
import sys
from scripts.check_shape import check_frontend
v = []
check_frontend(v)
if v:
    print("\n".join(v))
    sys.exit(1)
'; then
    record "frontend" 0
  else
    record "frontend" 1 "frontend build/test/F1-F6 failed"
  fi
else
  record "frontend" 1 "frontend missing"
fi

# 8. writes: UPDATE tasks / INSERT INTO events only in pivot_ledger/
if [ -d pivot_ledger ] && [ -n "$(find pivot_ledger -name '*.py')" ]; then
  bad=$(grep -rnE "UPDATE[[:space:]]+tasks|INSERT[[:space:]]+INTO[[:space:]]+events" --include='*.py' pivot_ai pivot_loop pivot_tools pivot_app pivot_worker pivot_im 2>/dev/null || true)
  good=$(grep -rnE "UPDATE[[:space:]]+tasks|INSERT[[:space:]]+INTO[[:space:]]+events" --include='*.py' pivot_ledger 2>/dev/null || true)
  if [ -z "$bad" ] && [ -n "$good" ]; then
    record "writes" 0
  else
    record "writes" 1 "writes boundary invalid"
  fi
else
  record "writes" 1 "pivot_ledger missing"
fi

for line in "${results[@]}"; do
  echo "$line"
done
echo "DONE ${pass_count}/8"
[ "$pass_count" -eq 8 ]
