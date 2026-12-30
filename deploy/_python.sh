# shellcheck shell=bash
# Resolve a Python 3.10+ interpreter for the deploy scripts (sourced, not executed).

HAOYUAN_PY="${HAOYUAN_PYTHON:-}"
if [ -z "$HAOYUAN_PY" ]; then
  if command -v python3 >/dev/null 2>&1; then
    HAOYUAN_PY=python3
  elif command -v python >/dev/null 2>&1; then
    HAOYUAN_PY=python
  else
    echo "[HaoYuan] 未找到 Python 3.10+。macOS 可执行：xcode-select --install 或 brew install python@3.12。" >&2
    exit 1
  fi
fi
if ! "$HAOYUAN_PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
  PY_VERSION="$("$HAOYUAN_PY" --version 2>&1 || true)"
  echo "[HaoYuan] Python 版本过低：${PY_VERSION}，需要 Python 3.10+。macOS 可用 brew install python@3.12。" >&2
  exit 1
fi
