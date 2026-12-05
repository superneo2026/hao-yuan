from __future__ import annotations

import re
from typing import Any

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
FIELD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{0,63}$")
SCOPES = {"official", "custom"}
AUTH_MODES = {"token", "basic", "oauth", "tenant", "none"}
FIELD_TYPES = {"text", "password", "url", "email", "number", "select"}


class ConnectorManifestError(ValueError):
    pass


def is_connector(manifest: Any) -> bool:
    return (
        isinstance(manifest, dict)
        and str(manifest.get("kind") or "") == "connector"
        and isinstance(manifest.get("connector"), dict)
    )


def _clean_fields(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConnectorManifestError("connector.auth.fields must be a list")
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ConnectorManifestError("connector.auth.fields items must be objects")
        key = str(item.get("key") or "").strip()
        if not FIELD_RE.match(key):
            raise ConnectorManifestError(f"invalid connector field key: {key!r}")
        if key in seen:
            raise ConnectorManifestError(f"duplicate connector field key: {key}")
        seen.add(key)
        field_type = str(item.get("type") or "text").strip()
        if field_type not in FIELD_TYPES:
            field_type = "text"
        fields.append(
            {
                "key": key,
                "label": str(item.get("label") or key).strip()[:80],
                "secret": bool(item.get("secret", False)),
                "required": bool(item.get("required", False)),
                "default": item.get("default"),
                "placeholder": str(item.get("placeholder") or "").strip()[:120],
                "help": str(item.get("help") or "").strip()[:300],
                "type": field_type,
            }
        )
    return fields


def _clean_strings(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ConnectorManifestError(f"connector.{label} must be a list of strings")
    return [item.strip() for item in value]


def validate_connector(manifest: Any) -> dict[str, Any] | None:
    if not is_connector(manifest):
        return None
    raw = manifest["connector"]
    category = str(raw.get("category") or "other").strip()[:40] or "other"
    scope = str(raw.get("scope") or "official").strip()
    if scope not in SCOPES:
        scope = "official"
    auth = raw.get("auth") if isinstance(raw.get("auth"), dict) else {}
    fields = _clean_fields(auth.get("fields"))
    modes = [str(mode) for mode in (auth.get("modes") or []) if str(mode) in AUTH_MODES]
    default_mode = str(auth.get("default") or (modes[0] if modes else "token"))
    if default_mode not in AUTH_MODES:
        default_mode = "token"
    return {
        "category": category,
        "scope": scope,
        "author": str(raw.get("author") or manifest.get("author") or "HaoYuan")[:80],
        "homepage": str(raw.get("homepage") or "")[:300],
        "auth": {
            "modes": modes or [default_mode],
            "default": default_mode,
            "fields": fields,
        },
        "capabilities": _clean_strings(raw.get("capabilities"), "capabilities"),
        "tools": _clean_strings(raw.get("tools"), "tools"),
    }


def secret_keys(connector: dict[str, Any]) -> set[str]:
    auth = connector.get("auth") if isinstance(connector.get("auth"), dict) else {}
    return {field["key"] for field in auth.get("fields") or [] if field.get("secret")}


def mask_value(value: Any) -> str:
    text = "" if value is None else str(value)
    if not text:
        return ""
    if len(text) <= 4:
        return "****"
    return f"****{text[-4:]}"


def public_config(connector: dict[str, Any], config: dict[str, Any] | None) -> dict[str, Any]:
    config = config or {}
    hidden = secret_keys(connector)
    view: dict[str, Any] = {}
    safe_internal = {"_mode", "_connected"}
    for key, value in config.items():
        if key in hidden:
            view[key] = mask_value(value)
        elif key.startswith("_"):
            if key in safe_internal:
                view[key] = value
            else:
                view[key] = mask_value(value)
        else:
            view[key] = value
    return view


def is_configured(connector: dict[str, Any], config: dict[str, Any] | None) -> bool:
    config = config or {}
    auth = connector.get("auth") if isinstance(connector.get("auth"), dict) else {}
    for field in auth.get("fields") or []:
        if not field.get("required"):
            continue
        value = config.get(field["key"])
        if value is None or (isinstance(value, str) and not value.strip()):
            return False
    return bool(config)
