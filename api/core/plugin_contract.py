from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from configs.configs import APP_VERSION, DATA_DIR

PLUGIN_API_VERSION = 1

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

KNOWN_PERMISSIONS = {
    "agents",
    "events",
    "hooks",
    "middleware",
    "routers",
    "skills",
    "storage",
    "tools",
}


class PluginManifestError(ValueError):
    pass


@dataclass(frozen=True)
class PluginPaths:
    data_dir: Path
    cache_dir: Path
    temp_dir: Path


def _clean_name(value: Any, fallback: str) -> str:
    name = str(value or fallback).strip()
    if not NAME_RE.match(name):
        raise PluginManifestError(f"invalid plugin name: {name!r}")
    return name


def _clean_text(manifest: dict[str, Any], key: str, default: str, limit: int) -> str:
    value = manifest.get(key, default)
    if not isinstance(value, str):
        raise PluginManifestError(f"{key} must be a string")
    value = value.strip()
    if not value or len(value) > limit:
        raise PluginManifestError(f"{key} must be 1-{limit} characters")
    return value


def _clean_path(directory: Path, value: Any, key: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PluginManifestError(f"{key} must be a relative path")
    relative = Path(value.strip())
    if relative.is_absolute() or ".." in relative.parts or ":" in value:
        raise PluginManifestError(f"{key} escapes the plugin directory")
    target = (directory / relative).resolve()
    try:
        target.relative_to(directory.resolve())
    except ValueError as exc:
        raise PluginManifestError(f"{key} escapes the plugin directory") from exc
    return relative.as_posix()


def _version_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", str(value))[:6])


def _check_host_version(minimum: Any) -> None:
    if minimum in (None, ""):
        return
    if not isinstance(minimum, str) or not minimum.strip():
        raise PluginManifestError("min_host_version must be a string")
    if _version_tuple(APP_VERSION) < _version_tuple(minimum):
        raise PluginManifestError(
            f"requires host >= {minimum.strip()} (current {APP_VERSION})"
        )


def _clean_string_list(value: Any, key: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise PluginManifestError(f"{key} must be a list of strings")
    return [item.strip() for item in value]


def _clean_frontend(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PluginManifestError("frontend must be an object")
    frontend = dict(value)
    if "app" in frontend and not isinstance(frontend["app"], str):
        raise PluginManifestError("frontend.app must be a string")
    nav = frontend.get("nav")
    if nav is not None:
        if not isinstance(nav, list):
            raise PluginManifestError("frontend.nav must be a list")
        clean_nav: list[dict[str, Any]] = []
        for item in nav:
            if not isinstance(item, dict):
                raise PluginManifestError("frontend.nav items must be objects")
            entry = dict(item)
            for key in ("label", "path", "icon", "app"):
                if key in entry and not isinstance(entry[key], str):
                    raise PluginManifestError(f"frontend.nav.{key} must be a string")
            clean_nav.append(entry)
        frontend["nav"] = clean_nav
    commands = frontend.get("commands")
    if commands is not None:
        if not isinstance(commands, list) or any(not isinstance(item, dict) for item in commands):
            raise PluginManifestError("frontend.commands must be a list of objects")
        frontend["commands"] = [dict(item) for item in commands]
    delivery = frontend.get("token_delivery")
    if delivery is not None and delivery not in {"query", "postmessage"}:
        raise PluginManifestError("frontend.token_delivery must be 'query' or 'postmessage'")
    sandbox = frontend.get("sandbox")
    if sandbox is not None and not isinstance(sandbox, bool):
        raise PluginManifestError("frontend.sandbox must be a boolean")
    return frontend


def validate_manifest(manifest: Any, directory: Path, source: str) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise PluginManifestError("manifest must be an object")
    directory = Path(directory).resolve()
    data = dict(manifest)
    data["name"] = _clean_name(data.get("name"), directory.name)
    data["title"] = _clean_text(data, "title", data["name"], 200)
    data["version"] = _clean_text(data, "version", "1.0.0", 64)
    try:
        api_version = int(data.get("api_version", PLUGIN_API_VERSION))
    except (TypeError, ValueError) as exc:
        raise PluginManifestError("api_version must be an integer") from exc
    if api_version != PLUGIN_API_VERSION:
        raise PluginManifestError(
            f"unsupported api_version {api_version} (host supports {PLUGIN_API_VERSION})"
        )
    data["api_version"] = api_version
    _check_host_version(data.get("min_host_version"))
    permissions = data.get("permissions")
    if permissions is not None:
        permissions = _clean_string_list(permissions, "permissions")
        unknown = sorted(set(permissions) - KNOWN_PERMISSIONS)
        if unknown:
            raise PluginManifestError(f"unknown permissions: {', '.join(unknown)}")
        data["permissions"] = sorted(set(permissions))
    data["requires"] = _clean_string_list(data.get("requires"), "requires")
    data["system_deps"] = _clean_string_list(data.get("system_deps"), "system_deps")
    data["backend"] = _clean_path(directory, data.get("backend"), "backend")
    data["routes"] = _clean_path(directory, data.get("routes"), "routes")
    data["frontend"] = _clean_frontend(data.get("frontend"))
    data["always_load"] = bool(data.get("always_load", False))
    data["default_enabled"] = bool(data.get("default_enabled", True))
    data["_dir"] = str(directory)
    data["_source"] = source
    return data


def plugin_data_dir(name: str, create: bool = True) -> Path:
    clean = _clean_name(name, name)
    path = Path(DATA_DIR) / "plugin-data" / clean
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def plugin_paths(name: str) -> PluginPaths:
    root = plugin_data_dir(name)
    cache = root / "cache"
    temp = root / "tmp"
    cache.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    return PluginPaths(data_dir=root, cache_dir=cache, temp_dir=temp)
