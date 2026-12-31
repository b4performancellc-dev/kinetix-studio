#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ -d ".venv" ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

PORT="${PORT:-8000}"
URL="http://127.0.0.1:${PORT}"

# Privacy & local-only guarantees for Mac mini:
# 1. Bound strictly to 127.0.0.1 (unreachable from LAN / Wi-Fi)
# 2. Zero Hugging Face telemetry or external tracking
export PYTORCH_ENABLE_MPS_FALLBACK=1
export HF_HUB_DISABLE_TELEMETRY=1
export DO_NOT_TRACK=1

echo "Starting Kinetix Studio locally at ${URL} (loopback only) ..."

# Open browser automatically on macOS once server is up
if [[ "$(uname -s)" == "Darwin" ]]; then
  (sleep 1.5 && open "${URL}") &
fi

exec uvicorn backend.main:app --host 127.0.0.1 --port "${PORT}"
