#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x ".venv/bin/python" ]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c "import PySide6, PIL, srctools, imageio_ffmpeg" 2>/dev/null; then
  echo "[L4D2 Mod Manager] Installing/updating viewer and GUI dependencies..."
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python main.py "$@"
