from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from core.connector_http import redact
from core.connector_vault import vault_dir

_LOCK = threading.RLock()
_MAX_BYTES = 2 * 1024 * 1024


def _path() -> Path:
    return vault_dir() / "audit.jsonl"


def _rotate(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > _MAX_BYTES:
            backup = path.with_name("audit.1.jsonl")
            path.replace(backup)
    except OSError:
        pass


def record(connector: str, action: str, ok: bool, detail: Any = "") -> None:
    entry = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "connector": str(connector or ""),
        "action": str(action or ""),
        "ok": bool(ok),
        "detail": redact(detail)[:500],
    }
    path = _path()
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with _LOCK:
        _rotate(path)
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
            try:
                import os

                os.chmod(path, 0o600)
            except OSError:
                pass
        except OSError:
            pass


def read(limit: int = 100) -> list[dict[str, Any]]:
    path = _path()
    if not path.is_file():
        return []
    limit = max(1, min(int(limit or 100), 1000))
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    items: list[dict[str, Any]] = []
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except ValueError:
            continue
        if len(items) >= limit:
            break
    return items
