#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

PY=python3
if ! command -v python3 >/dev/null 2>&1; then
  PY=python
fi
exec "$PY" api/haoyuan_engine.py serve --restart --detach "$@"
