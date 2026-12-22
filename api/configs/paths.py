from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Single source of truth for the local data directory used by every HaoYuan
# install mode (source, npm, desktop, VS Code). Kept dependency-free so the
# unified engine can import it before the virtualenv is ready.

DATA_DIR_ENV = "HAOYUAN_DATA_DIR"
DATA_CONFIG_ENV = "HAOYUAN_DATA_CONFIG"
DATA_CONFIG_NAME = "data.json"


def config_path() -> Path:
    override = os.getenv("HAOYUAN_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "haoyuan" / "config.json"


def data_config_path(config_file: Path | str | None = None) -> Path:
    override = os.getenv(DATA_CONFIG_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    config_override = os.getenv("HAOYUAN_CONFIG", "").strip()
    if config_override:
        return Path(config_override).expanduser().with_name(DATA_CONFIG_NAME)
    if config_file not in (None, ""):
        return Path(config_file).expanduser().with_name(DATA_CONFIG_NAME)
    return Path.home() / ".config" / "haoyuan" / DATA_CONFIG_NAME


def default_user_data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
        return (base / "HaoYuan" / "data").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "HaoYuan" / "data").resolve()
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return (base / "haoyuan").resolve()


def _read_json_dict(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _data_dir_from_config(data: dict) -> str:
    for key in ("data_dir", "DATA_DIR"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for key in ("db_path", "DB_PATH"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            db_path = Path(value.strip()).expanduser()
            return str(db_path.parent)
    return ""


def configured_data_dir(config_file: Path | str | None = None) -> str:
    dedicated = _data_dir_from_config(_read_json_dict(data_config_path(config_file)))
    if dedicated:
        return dedicated
    path = Path(config_file).expanduser() if config_file else config_path()
    return _data_dir_from_config(_read_json_dict(path))


def ensure_data_config(
    data_dir: str | os.PathLike | None = None,
    *,
    config_file: Path | str | None = None,
) -> Path | None:
    """Persist the shared data location once so every install mode finds it."""
    path = data_config_path(config_file)
    if path.exists():
        return path
    target_dir = Path(data_dir).expanduser().resolve() if data_dir else default_user_data_dir()
    payload = {
        "_help": (
            "HaoYuan shared data location. All install modes (web/npm/desktop/VS Code) "
            "read this file first so they share the same haoyuan.db. Restart HaoYuan after editing."
        ),
        "schema": 1,
        "data_dir": str(target_dir),
        "db_path": str(target_dir / "haoyuan.db"),
    }
    temp = path.with_name(f".{path.name}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        return None
    return path


def resolve_data_dir(
    explicit: str | os.PathLike | None = None,
    *,
    config: str | os.PathLike | None = None,
) -> Path:
    """Resolution order: --data-dir > HAOYUAN_DATA_DIR > data.json > config DATA_DIR > unified user dir."""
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
