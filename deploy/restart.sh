#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/.."
source "$SCRIPT_DIR/_python.sh"
exec "$HAOYUAN_PY" api/haoyuan_engine.py serve --restart --detach "$@"
