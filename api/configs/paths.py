from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Single source of truth for the local data directory used by every HaoYuan
# install mode (source, npm, desktop, VS Code). Kept dependency-free so the
# unified engine can import it before the virtualenv is ready.

DATA_DIR_ENV = "HAOYUAN_DATA_DIR"


def config_path() -> Path:
    override = os.getenv("HAOYUAN_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "haoyuan" / "config.json"


def default_user_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
        return (base / "HaoYuan" / "data").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "HaoYuan" / "data").resolve()
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return (base / "haoyuan").resolve()


def configured_data_dir(config_file: Path | str | None = None) -> str:
    path = Path(config_file).expanduser() if config_file else config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    for key in ("DATA_DIR", "data_dir"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def resolve_data_dir(
    explicit: str | os.PathLike | None = None,
    *,
    config: str | os.PathLike | None = None,
) -> Path:
    """Resolution order: --data-dir > HAOYUAN_DATA_DIR > config DATA_DIR > unified user dir."""
    if explicit not in (None, ""):
        return Path(explicit).expanduser().resolve()
    env_dir = os.getenv(DATA_DIR_ENV, "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    config_file = Path(config).expanduser() if config not in (None, "") else None
    configured = configured_data_dir(config_file)
    if configured:
        return Path(configured).expanduser().resolve()
    return default_user_data_dir()
