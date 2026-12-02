#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [[ ! -f frontend/dist/index.html ]]; then
  (
    cd frontend
    if [[ ! -x node_modules/.bin/vite ]]; then npm ci; fi
    npm run build
  )
fi
if command -v uv >/dev/null; then
  uv sync --locked --no-dev --inexact
elif [[ ! -x .venv/bin/uvicorn ]]; then
  echo "Install uv to prepare the OpenXiv Python environment." >&2
  exit 1
fi

# Use the machine's local hostname on macOS without baking it into the release.
if [[ -z "${OPENXIV_HOST:-${HOST:-}}" && "$(uname -s)" == Darwin ]]; then
  export OPENXIV_HOST="$(hostname)"
fi
exec .venv/bin/python -c 'from paper_studio import main; main()'
