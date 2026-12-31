#!/usr/bin/env bash
set -euo pipefail

echo "=================================================="
echo "  Kinetix Studio — Apple Silicon ($0) Setup"
echo "=================================================="

ARCH="$(uname -m)"
OS="$(uname -s)"
echo "Detected: ${OS} (${ARCH})"

if [[ "${OS}" == "Darwin" && "${ARCH}" == "arm64" ]]; then
  RAM_BYTES="$(sysctl -n hw.memsize)"
  RAM_GB="$((RAM_BYTES / 1024 / 1024 / 1024))"
  echo "Apple Silicon Unified Memory: ${RAM_GB} GB"
fi

# 1. Check FFmpeg (for MP4 encoding & multi-shot stitching)
if ! command -v ffmpeg >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Installing FFmpeg via Homebrew..."
    brew install ffmpeg
  else
    echo "Note: FFmpeg not found. Install Homebrew (https://brew.sh) and run 'brew install ffmpeg' for MP4 export."
  fi
else
  echo "FFmpeg found: $(command -v ffmpeg)"
fi

# 2. Create isolated Python virtual environment
PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ ! -d ".venv" ]]; then
  echo "Creating Python virtual environment (.venv)..."
  "${PYTHON_BIN}" -m venv .venv
fi

source .venv/bin/activate
python -m pip install --upgrade pip

echo "Installing Kinetix Studio core dependencies..."
pip install -r requirements.txt

echo ""
echo "Installing Apple Silicon MPS open-weights video engines (PyTorch + Diffusers for LTX-Video & Wan 2.1)..."
pip install -r requirements-apple-silicon.txt

echo ""
echo "Setup complete! Launch Kinetix Studio anytime with:"
echo "  ./start.sh"
echo ""
echo "Zero subscriptions. Zero API bills. Everything runs locally on your Mac."
