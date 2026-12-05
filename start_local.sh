#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

BACKEND_HOST="${BACKEND_HOST:-${HOST:-127.0.0.1}}"
BACKEND_PORT="${BACKEND_PORT:-${PORT:-8000}}"
FRONTEND_HOST="${FRONTEND_HOST:-127.0.0.1}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

# Ensure Vite dev proxy matches configured backend host/port
export VITE_BACKEND_URL="${VITE_BACKEND_URL:-http://${BACKEND_HOST}:${BACKEND_PORT}}"
export VITE_WS_URL="${VITE_WS_URL:-ws://${BACKEND_HOST}:${BACKEND_PORT}}"

# Prevent shell proxy variables from hijacking loopback /api, /ws, and RTSP checks
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy

UVICORN_BIN="$ROOT_DIR/.venv/bin/uvicorn"
PYTHON_BIN="$ROOT_DIR/.venv/bin/python"

if [[ ! -x "$UVICORN_BIN" ]]; then
  echo "ERROR: Python virtual environment missing at .venv (uvicorn not found)." >&2
  echo "Run: python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt -r cv_engine/requirements.txt" >&2
  exit 1
fi

if [[ ! -d "$ROOT_DIR/frontend/node_modules" ]]; then
  echo "ERROR: frontend/node_modules missing." >&2
  echo "Run: (cd frontend && npm install)" >&2
  exit 1
fi

# Prevent duplicate server instances on default local ports
for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "ERROR: Port $port is already in use (another server instance may already be running):" >&2
    lsof -nP -iTCP:"$port" -sTCP:LISTEN >&2
    echo "Stop the existing process before running ./start_local.sh." >&2
    exit 1
  fi
done

# Ensure local model cache & data dirs exist without wiping data/tablepulse.db
mkdir -p "$ROOT_DIR/data/models" "$ROOT_DIR/data/test_videos"

# Ultralytics offline/no-autoinstall guard when cached models already exist
export ULTRALYTICS_AUTOINSTALL=false
export YOLO_VERBOSE=false

BACKEND_PID=""
FRONTEND_PID=""
CLEANED_UP=0

cleanup() {
  if [[ "$CLEANED_UP" -eq 1 ]]; then
    return
  fi
  CLEANED_UP=1
  echo ""
  echo "Shutting down TablePulse AI local servers..."
  if [[ -n "$FRONTEND_PID" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
    pkill -TERM -P "$FRONTEND_PID" 2>/dev/null || true
    kill -TERM "$FRONTEND_PID" 2>/dev/null || true
  fi
  if [[ -n "$BACKEND_PID" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    pkill -TERM -P "$BACKEND_PID" 2>/dev/null || true
    kill -TERM "$BACKEND_PID" 2>/dev/null || true
  fi
  wait 2>/dev/null || true
  echo "Shutdown complete."
}

trap 'cleanup; exit 0' INT TERM
trap cleanup EXIT

echo "Starting TablePulse AI Backend on http://${BACKEND_HOST}:${BACKEND_PORT} ..."
"$UVICORN_BIN" backend.app.main:app --host "$BACKEND_HOST" --port "$BACKEND_PORT" \
  > >(awk '{print "[backend] " $0; fflush()}') 2>&1 &
BACKEND_PID=$!

# Wait for backend health check
READY_BACKEND=0
for _ in $(seq 1 40); do
  if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "ERROR: Backend process exited unexpectedly during startup." >&2
    exit 1
  fi
  if "$PYTHON_BIN" -c "import urllib.request; r = urllib.request.urlopen('http://${BACKEND_HOST}:${BACKEND_PORT}/api/health', timeout=1.5); exit(0 if r.status == 200 else 1)" 2>/dev/null; then
    READY_BACKEND=1
    break
  fi
  sleep 0.5
done

if [[ "$READY_BACKEND" -ne 1 ]]; then
  echo "ERROR: Backend did not become healthy within 20 seconds." >&2
  exit 1
fi

echo "Backend ready. Starting Vite Frontend on http://${FRONTEND_HOST}:${FRONTEND_PORT} ..."
(
  cd "$ROOT_DIR/frontend"
  exec npm run dev -- --host "$FRONTEND_HOST" --port "$FRONTEND_PORT"
) > >(awk '{print "[frontend] " $0; fflush()}') 2>&1 &
FRONTEND_PID=$!

# Wait for frontend dev server
READY_FRONTEND=0
for _ in $(seq 1 40); do
  if ! kill -0 "$FRONTEND_PID" 2>/dev/null; then
    echo "ERROR: Frontend process exited unexpectedly during startup." >&2
    exit 1
  fi
  if "$PYTHON_BIN" -c "import urllib.request; r = urllib.request.urlopen('http://${FRONTEND_HOST}:${FRONTEND_PORT}/', timeout=1.5); exit(0 if r.status < 500 else 1)" 2>/dev/null; then
    READY_FRONTEND=1
    break
  fi
  sleep 0.5
done

if [[ "$READY_FRONTEND" -ne 1 ]]; then
  echo "ERROR: Frontend did not start within 20 seconds." >&2
  exit 1
fi

echo ""
echo "==================================================================="
echo "TablePulse AI is running locally!"
echo "  Frontend UI : http://${FRONTEND_HOST}:${FRONTEND_PORT}"
echo "  Backend API : http://${BACKEND_HOST}:${BACKEND_PORT}"
echo "  API Docs    : http://${BACKEND_HOST}:${BACKEND_PORT}/docs"
echo "  Database    : ${SQLITE_PATH:-./data/tablepulse.db} (preserved)"
echo "Press Ctrl+C to stop both servers cleanly."
echo "==================================================================="
echo ""

# Monitor both child processes; exit non-zero if either crashes
while true; do
  if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "ERROR: Backend stopped unexpectedly." >&2
    exit 1
  fi
  if ! kill -0 "$FRONTEND_PID" 2>/dev/null; then
    echo "ERROR: Frontend stopped unexpectedly." >&2
    exit 1
  fi
  sleep 1
done
