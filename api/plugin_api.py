from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from configs.configs import (
    API_DIR,
    CONNECTORS_DIR,
    DATA_DIR,
    GITIGNORE_PLUGINS_DIR,
    PLUGINS_DIR,
    USER_PLUGINS_DIR,
    prefix,
)
from core.plugin_contract import PLUGIN_API_VERSION, PluginPaths, plugin_data_dir, plugin_paths

API_VERSION = PLUGIN_API_VERSION
API_PREFIX = prefix
DATA_ROOT = Path(DATA_DIR)
API_ROOT = Path(API_DIR)
PLUGINS_ROOT = Path(PLUGINS_DIR)
GITIGNORE_PLUGINS_ROOT = Path(GITIGNORE_PLUGINS_DIR)
USER_PLUGINS_ROOT = Path(USER_PLUGINS_DIR)
CONNECTORS_ROOT = Path(CONNECTORS_DIR)


def ok(data: Any = None, message: str = "") -> dict[str, Any]:
    return {"code": 200, "data": data, "message": message}


def fail(message: str, code: int = 400, data: Any = None) -> dict[str, Any]:
    return {"code": code, "data": data, "message": message}


def harness_instance():
    from core.harness import harness_instance as _instance

    return _instance()


async def get_harness():
    from core.harness import get_harness as _get

    return await _get()


def new_id(kind: str = "id") -> str:
    from core.storage import new_id as _new_id

    return _new_id(kind)


def now() -> str:
    from core.storage import now as _now

    return _now()


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(target)


__all__ = [
    "API_PREFIX",
    "API_ROOT",
    "API_VERSION",
    "CONNECTORS_ROOT",
    "DATA_ROOT",
    "GITIGNORE_PLUGINS_ROOT",
    "PLUGINS_ROOT",
    "PluginPaths",
    "USER_PLUGINS_ROOT",
    "fail",
    "get_harness",
    "harness_instance",
    "new_id",
    "now",
    "ok",
    "plugin_data_dir",
    "plugin_paths",
    "read_json",
    "write_json",
]
