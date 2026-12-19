from __future__ import annotations

import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any

from configs.configs import DATA_DIR, INSTALLED_CONNECTORS_DIR, LOCAL_CONNECTORS_DIR
from core import connector_audit as audit
from core import connector_vault as vault
from core import mcp_client
from core.connector_contract import (
    NAME_RE,
    is_configured,
    public_config,
    validate_connector,
)
from core.connector_http import ConnectorError, request_json


def _harness():
    from core.harness import harness_instance

    return harness_instance()


def _maybe(value: Any) -> Any:
    return value


async def _await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _connector_meta(manifest: dict[str, Any] | None) -> dict[str, Any] | None:
    try:
        return validate_connector(manifest or {})
    except ValueError:
        return None


def _raw(name: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    harness = _harness()
    manifest = harness.plugins.manifests.get(name)
    meta = _connector_meta(manifest)
    if manifest is None or meta is None:
        return None
    if str(manifest.get("_source") or "") != "connector":
        return None
    return manifest, meta, vault.load(name)


def _view(name: str) -> dict[str, Any] | None:
    raw = _raw(name)
    if raw is None:
        return None
    manifest, meta, config = raw
    harness = _harness()
    directory = Path(manifest.get("_dir") or "")
    try:
        parent = directory.resolve().parent
        if parent == Path(LOCAL_CONNECTORS_DIR).resolve():
            origin = "local"
        elif parent == Path(INSTALLED_CONNECTORS_DIR).resolve():
            origin = "installed"
        else:
            origin = "builtin"
    except (OSError, ValueError):
        origin = "builtin"
    return {
        "name": name,
        "title": manifest.get("title", name),
        "version": manifest.get("version", "1.0.0"),
        "description": manifest.get("description", ""),
        "author": meta.get("author", "HaoYuan"),
        "category": meta["category"],
        "scope": meta["scope"],
        "auth": meta["auth"],
        "capabilities": meta.get("capabilities", []),
        "tools": meta.get("tools", []),
        "homepage": meta.get("homepage", ""),
        "source": "official",
        "origin": origin,
        "enabled": bool(harness.plugins.enabled.get(name, False)),
        "loaded": bool(harness.plugins.loaded.get(name, False)),
        "error": harness.plugins.errors.get(name, ""),
        "configured": is_configured(meta, config),
        "config": public_config(meta, config),
        "_connector": meta,
    }


def list_connectors(scope: str = "", category: str = "", query: str = "") -> list[dict[str, Any]]:
    harness = _harness()
    text = str(query or "").strip().lower()
    items: list[dict[str, Any]] = []
    for name in list(harness.plugins.manifests.keys()):
        view = _view(name)
        if view is None:
            continue
        if scope and view["scope"] != scope:
            continue
        if category and view["category"] != category:
            continue
        if text:
            haystack = " ".join(
                [view["name"], view["title"], view["description"], *view.get("capabilities", [])]
            ).lower()
            if text not in haystack:
                continue
        items.append(view)
    items.sort(key=lambda item: (item["scope"] != "official", item["category"], item["name"]))
    return items


def list_categories() -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for item in list_connectors():
        entry = seen.setdefault(item["category"], {"id": item["category"], "count": 0})
        entry["count"] += 1
    return sorted(seen.values(), key=lambda item: item["id"])


def get_connector(name: str) -> dict[str, Any] | None:
    return _view(name)


def _module(name: str):
    return sys.modules.get(f"haoyuan_plugin_{name}")


def _context(name: str):
    return _harness().plugins.contexts.get(name)


def _filter_values(meta: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    fields = meta["auth"].get("fields") or []
    allowed = {field["key"] for field in fields}
    secret_keys = {field["key"] for field in fields if field.get("secret")}
    cleaned: dict[str, Any] = {}
    for key, value in (values or {}).items():
        if key not in allowed:
            continue
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if key in secret_keys and isinstance(value, str) and value.startswith("****"):
            continue
        cleaned[key] = value
    return cleaned


def _missing_required(meta: dict[str, Any], config: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for field in meta["auth"].get("fields") or []:
        if not field.get("required"):
            continue
        value = config.get(field["key"])
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field.get("label") or field["key"])
    return missing


async def connect_connector(name: str, values: dict[str, Any], mode: str = "") -> dict[str, Any]:
    raw = _raw(name)
    if raw is None:
        raise ConnectorError("连接器不存在")
    _, meta, existing = raw
    config = dict(existing)
    config.update(_filter_values(meta, values))
    if mode:
        config["_mode"] = mode
    missing = _missing_required(meta, config)
    if missing:
        audit.record(name, "connect", False, "缺少必填项: " + "、".join(missing))
        raise ConnectorError("缺少必填项: " + "、" + "、".join(missing))

    harness = _harness()
    await harness.set_plugin_enabled(name, True)
    module = _module(name)
    context = _context(name)
    if module is not None and context is not None and hasattr(module, "connect"):
        result = await _await(module.connect(context, dict(config)))
        if isinstance(result, dict):
            config.update(result)

    vault.save(name, config)
    await harness.set_plugin_enabled(name, True)
    audit.record(name, "connect", True, f"mode={config.get('_mode', '')}")
    return _view(name) or {}


async def test_connector(name: str) -> dict[str, Any]:
    raw = _raw(name)
    if raw is None:
        raise ConnectorError("连接器不存在")
    _, meta, config = raw
    if not is_configured(meta, config):
        raise ConnectorError("连接器尚未配置，请先填写凭据")
    harness = _harness()
    if not harness.plugins.enabled.get(name):
        await harness.set_plugin_enabled(name, True)
    module = _module(name)
    context = _context(name)
    if module is None or context is None:
        raise ConnectorError("连接器加载失败，请查看错误信息")
    hook = getattr(module, "test", None)
    if not callable(hook):
        return {"ok": True, "message": "连接器已配置（无测试钩子）"}
    try:
        result = await _await(hook(context))
    except Exception as exc:
        audit.record(name, "test", False, str(exc))
        raise
    audit.record(name, "test", True)
    return result if isinstance(result, dict) else {"ok": True, "message": str(result)}


async def disconnect_connector(name: str) -> dict[str, Any]:
    raw = _raw(name)
    if raw is None:
        raise ConnectorError("连接器不存在")
    harness = _harness()
    module = _module(name)
    context = _context(name)
    hook = getattr(module, "disconnect", None) if module else None
    if callable(hook) and context is not None:
        try:
            await _await(hook(context))
        except Exception:
            pass
    vault.delete(name)
    await harness.set_plugin_enabled(name, False)
    audit.record(name, "disconnect", True)
    return _view(name) or {}


async def set_enabled(name: str, enabled: bool) -> dict[str, Any]:
    raw = _raw(name)
    if raw is None:
        raise ConnectorError("连接器不存在")
    await _harness().set_plugin_enabled(name, enabled)
    return _view(name) or {}


def _custom_dir() -> Path:
    path = vault.vault_dir() / "custom"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _custom_path(name: str) -> Path:
    if not NAME_RE.match(name or ""):
        raise ConnectorError("自定义连接器名称不合法")
    return _custom_dir() / f"{name}.json"


def load_custom(name: str) -> dict[str, Any] | None:
    path = _custom_path(name)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _custom_view(name: str, definition: dict[str, Any]) -> dict[str, Any]:
    config = vault.load(name)
    secret = config.get("token") or ""
    return {
        "name": name,
        "title": definition.get("title", name),
        "description": definition.get("description", ""),
        "category": definition.get("category", "other"),
        "scope": "custom",
        "type": definition.get("type", "http"),
        "auth": definition.get("auth", {"type": "none"}),
        "actions": sorted((definition.get("actions") or {}).keys()),
        "action_defs": definition.get("actions") or {},
        "base_url": definition.get("base_url", ""),
        "mcp": definition.get("mcp") or {},
        "enabled": bool(definition.get("enabled", True)),
        "configured": bool(secret) or (definition.get("auth", {}).get("type") in (None, "", "none")),
        "token": (f"****{secret[-4:]}" if secret else ""),
    }


def list_custom() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for path in sorted(_custom_dir().glob("*.json")):
        definition = load_custom(path.stem)
        if definition is None:
            continue
        items.append(_custom_view(path.stem, definition))
    return items


def save_custom(name: str, definition: dict[str, Any], token: str = "") -> dict[str, Any]:
    path = _custom_path(name)
    data = dict(definition or {})
    data["name"] = name
    data.setdefault("title", name)
    data.setdefault("category", "other")
    data.setdefault("type", "http")
    data.setdefault("enabled", True)
    if not isinstance(data.get("actions"), dict):
        data["actions"] = {}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if token:
        config = vault.load(name)
        config["token"] = token
        vault.save(name, config)
    audit.record(name, "custom.save", True, f"type={data.get('type')}")
    return _custom_view(name, data)


def get_custom(name: str) -> dict[str, Any] | None:
    definition = load_custom(name)
    if definition is None:
        return None
    return _custom_view(name, definition)


def delete_custom(name: str) -> None:
    path = _custom_path(name)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    vault.delete(name)
    audit.record(name, "custom.delete", True)


def _auth_headers(definition: dict[str, Any], config: dict[str, Any]) -> dict[str, str]:
    auth = definition.get("auth") if isinstance(definition.get("auth"), dict) else {}
    token = str(config.get("token") or "")
    kind = str(auth.get("type") or "none")
    if kind == "bearer" and token:
        return {"Authorization": f"Bearer {token}"}
    if kind == "header" and token:
        header = str(auth.get("header") or "X-API-Key")
        return {header: token}
    return {}


def _http_request_parts(definition: dict[str, Any], config: dict[str, Any], action: str, params: dict[str, Any]) -> tuple[str, str, dict[str, Any], dict[str, Any]]:
    actions = definition.get("actions") or {}
    spec = actions.get(action)
    if not isinstance(spec, dict):
        raise ConnectorError(f"未定义的 action: {action}")
    method = str(spec.get("method") or "GET").upper()
    path = str(spec.get("path") or "")
    base = str(definition.get("base_url") or "").rstrip("/")
    url = f"{base}{path}"
    headers = _auth_headers(definition, config)
    auth = definition.get("auth") if isinstance(definition.get("auth"), dict) else {}
    query: dict[str, Any] = {}
    if str(auth.get("type") or "") == "token_param":
        param = str(auth.get("param") or "access_token")
        query[param] = config.get("token", "")
    if method in {"GET", "DELETE"}:
        query.update(params)
        return method, url, headers, {"params": query, "json": None}
    return method, url, headers, {"params": query, "json": params}


async def test_custom(name: str) -> dict[str, Any]:
    definition = load_custom(name)
    if definition is None:
        raise ConnectorError("自定义连接器不存在")
    config = vault.load(name)
    if str(definition.get("type") or "http") == "mcp":
        mcp = dict(definition.get("mcp") or {})
        mcp["headers"] = {**mcp.get("headers", {}), **_auth_headers(definition, config)}
        tools = await mcp_client.list_tools(mcp)
        audit.record(name, "mcp.tools", True, f"tools={len(tools)}")
        return {"ok": True, "tools": [tool.get("name") for tool in tools]}
    headers = _auth_headers(definition, config)
    base = str(definition.get("base_url") or "").rstrip("/")
    test_spec = definition.get("test") if isinstance(definition.get("test"), dict) else {}
    method = str(test_spec.get("method") or "GET").upper()
    url = f"{base}{test_spec.get('path') or ''}"
    result = await request_json(method, url, headers=headers)
    return {"ok": True, "result": result}


async def invoke_custom(name: str, action: str, params: dict[str, Any] | None = None) -> Any:
    definition = load_custom(name)
    if definition is None:
        raise ConnectorError("自定义连接器不存在")
    config = vault.load(name)
    params = params or {}
    try:
        if str(definition.get("type") or "http") == "mcp":
            mcp = dict(definition.get("mcp") or {})
            mcp["headers"] = {**mcp.get("headers", {}), **_auth_headers(definition, config)}
            result = await mcp_client.call_tool(mcp, action, params)
        else:
            method, url, headers, kwargs = _http_request_parts(definition, config, action, params)
            result = await request_json(method, url, headers=headers, **kwargs)
    except Exception as exc:
        audit.record(name, f"invoke:{action}", False, str(exc))
        raise
    audit.record(name, f"invoke:{action}", True)
    return result


async def mcp_custom_tools(name: str) -> list[dict[str, Any]]:
    definition = load_custom(name)
    if definition is None:
        raise ConnectorError("自定义连接器不存在")
    if str(definition.get("type") or "http") != "mcp":
        raise ConnectorError("该连接器不是 MCP 类型")
    config = vault.load(name)
    mcp = dict(definition.get("mcp") or {})
    mcp["headers"] = {**mcp.get("headers", {}), **_auth_headers(definition, config)}
    tools = await mcp_client.list_tools(mcp)
    audit.record(name, "mcp.tools", True, f"tools={len(tools)}")
    return tools


async def mcp_custom_call(name: str, tool: str, arguments: dict[str, Any] | None = None) -> Any:
    definition = load_custom(name)
    if definition is None:
        raise ConnectorError("自定义连接器不存在")
    if str(definition.get("type") or "http") != "mcp":
        raise ConnectorError("该连接器不是 MCP 类型")
    config = vault.load(name)
    mcp = dict(definition.get("mcp") or {})
    mcp["headers"] = {**mcp.get("headers", {}), **_auth_headers(definition, config)}
    try:
        result = await mcp_client.call_tool(mcp, tool, arguments or {})
    except Exception as exc:
        audit.record(name, f"mcp.call:{tool}", False, str(exc))
        raise
    audit.record(name, f"mcp.call:{tool}", True)
    return result
