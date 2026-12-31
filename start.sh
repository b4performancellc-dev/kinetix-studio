#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ -d ".venv" ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

PORT="${PORT:-8000}"
URL="http://127.0.0.1:${PORT}"

# Enable MPS fallback for any unsupported PyTorch ops on Apple Silicon
export PYTORCH_ENABLE_MPS_FALLBACK=1

echo "Starting Kinetix Studio at ${URL} ..."

# Open browser automatically on macOS once server is up
if [[ "$(uname -s)" == "Darwin" ]]; then
  (sleep 1.5 && open "${URL}") &
fi

exec uvicorn backend.main:app --host 127.0.0.1 --port "${PORT}"
