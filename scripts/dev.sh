#!/usr/bin/env bash
set -euo pipefail
# Separate process groups also cover Uvicorn's reload worker and Vite's esbuild.
set -m

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
api_pid=""
web_pid=""

cleanup() {
  trap - EXIT INT TERM HUP
  for pid in "$web_pid" "$api_pid"; do
    if [[ -n "$pid" ]]; then kill -TERM -- "-$pid" 2>/dev/null || true; fi
  done
  for pid in "$web_pid" "$api_pid"; do
    if [[ -n "$pid" ]]; then wait "$pid" 2>/dev/null || true; fi
  done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

if [[ ! -x .venv/bin/uvicorn || ! -x frontend/node_modules/.bin/vite ]]; then
  echo "Missing .venv/bin/uvicorn or frontend/node_modules/.bin/vite" >&2
  exit 1
fi
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8788 --reload &
api_pid=$!
(cd frontend && exec ./node_modules/.bin/vite --host 127.0.0.1 --port 5178 --strictPort) &
web_pid=$!
printf 'OpenXiv  http://127.0.0.1:5178\nFastAPI       http://127.0.0.1:8788\n'

# macOS ships Bash 3.2, which lacks wait -n.
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$web_pid" 2>/dev/null; do
  sleep 0.5
done
if ! kill -0 "$api_pid" 2>/dev/null; then wait "$api_pid"; else wait "$web_pid"; fi
