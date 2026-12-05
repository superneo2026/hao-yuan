from __future__ import annotations

import asyncio
import json
import os
import shutil
from typing import Any

from core import connector_audit as audit
from core import connector_vault as vault
from core.connector_http import ConnectorError, request_json

DEFAULT_REGISTRY = "https://registry.npmjs.org"
_PLUGIN_CTX = None


def _name() -> str:
    return _PLUGIN_CTX.name


def _config(ctx=None) -> dict[str, Any]:
    return vault.load(_name())


def _registry(config: dict[str, Any]) -> str:
    return str(config.get("registry") or DEFAULT_REGISTRY).rstrip("/")


def _token(config: dict[str, Any]) -> str:
    token = str(config.get("token") or "")
    if not token:
        raise ConnectorError("npm Access Token 未配置")
    return token


def _headers(config: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(config)}", "Accept": "application/json"}


async def _call(config: dict[str, Any], action: str, method: str, url: str, **kwargs: Any) -> Any:
    try:
        result = await request_json(method, url, **kwargs)
    except Exception as exc:
        audit.record(_name(), action, False, str(exc))
        raise
    audit.record(_name(), action, True)
    return result


async def _whoami(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    return await _call(config, "whoami", "GET", f"{_registry(config)}/-/whoami", headers=_headers(config))


async def _package_info(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    name = str(args["package"]).replace("/", "%2F")
    data = await _call(config, "package.info", "GET", f"{_registry(config)}/{name}", headers=_headers(config))
    if isinstance(data, dict):
        return {
            "name": data.get("name"),
            "dist-tags": data.get("dist-tags", {}),
            "description": data.get("description", ""),
            "versions": sorted((data.get("versions") or {}).keys()),
        }
    return data


async def _version_list(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    name = str(args["package"]).replace("/", "%2F")
    data = await _call(config, "version.list", "GET", f"{_registry(config)}/{name}", headers=_headers(config))
    versions = sorted((data or {}).get("versions") or {})
    return {"package": args["package"], "versions": versions, "dist-tags": (data or {}).get("dist-tags", {})}


async def _dist_tag_set(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    name = str(args["package"]).replace("/", "%2F")
    tag = str(args["tag"])
    version = str(args["version"])
    headers = {**_headers(config), "Content-Type": "application/json"}
    return await _call(
        config,
        "dist-tag.set",
        "PUT",
        f"{_registry(config)}/-/package/{name}/dist-tags/{tag}",
        headers=headers,
        data=json.dumps(version),
    )


async def _publish(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    cwd = str(args.get("cwd") or "").strip()
    if not cwd:
        raise ConnectorError("发布需要提供项目目录 cwd")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        raise ConnectorError("未找到 npm 可执行文件")
    env = {"NPM_TOKEN": _token(config), "NPM_CONFIG_REGISTRY": _registry(config)}
    process = await asyncio.create_subprocess_exec(
        npm,
        "publish",
        "--registry",
        _registry(config),
        cwd=cwd,
        env={**os.environ, **env},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    output = (stdout or b"").decode("utf-8", "replace").strip()
    error = (stderr or b"").decode("utf-8", "replace").strip()
    if process.returncode != 0:
        audit.record(_name(), "publish", False, error or output)
        raise ConnectorError(f"npm publish 失败: {error or output}")
    audit.record(_name(), "publish", True, cwd)
    return {"ok": True, "output": output or "published"}


async def test(ctx) -> dict[str, Any]:
    config = _config()
    data = await _call(config, "whoami", "GET", f"{_registry(config)}/-/whoami", headers=_headers(config))
    return {"ok": True, "username": (data or {}).get("username", ""), "message": "npm 连接成功"}


def register(ctx) -> None:
    global _PLUGIN_CTX
    _PLUGIN_CTX = ctx
    ctx.register_tool(
        ctx.ToolSpec(
            name="npm.whoami",
            description="查看当前 npm 令牌对应的账号。",
            input_schema={"type": "object", "properties": {}},
            readonly=True,
        ),
        _whoami,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="npm.package.info",
            description="查询 npm 包信息与版本列表。",
            input_schema={
                "type": "object",
                "properties": {"package": {"type": "string"}},
                "required": ["package"],
            },
            readonly=True,
        ),
        _package_info,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="npm.version.list",
            description="列出 npm 包的所有版本与 dist-tag。",
            input_schema={
                "type": "object",
                "properties": {"package": {"type": "string"}},
                "required": ["package"],
            },
            readonly=True,
        ),
        _version_list,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="npm.dist-tag.set",
            description="设置 npm 包的 dist-tag 指向某个版本。",
            input_schema={
                "type": "object",
                "properties": {
                    "package": {"type": "string"},
                    "tag": {"type": "string"},
                    "version": {"type": "string"},
                },
                "required": ["package", "tag", "version"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _dist_tag_set,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="npm.publish",
            description="在指定项目目录执行 npm publish（需要项目 .npmrc 引用 NPM_TOKEN）。",
            input_schema={
                "type": "object",
                "properties": {"cwd": {"type": "string"}},
                "required": ["cwd"],
            },
            readonly=False,
            side_effect="irreversible",
            risk="high",
            confirm=True,
        ),
        _publish,
    )
