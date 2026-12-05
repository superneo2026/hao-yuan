from __future__ import annotations

import base64
from typing import Any

from core import connector_audit as audit
from core import connector_vault as vault
from core.connector_http import ConnectorError, request_json

DEFAULT_BASE = "https://api.github.com"
_PLUGIN_CTX = None


def _name() -> str:
    return _PLUGIN_CTX.name


def _config(ctx=None) -> dict[str, Any]:
    return vault.load(_name())


def _base(config: dict[str, Any]) -> str:
    return str(config.get("api_base") or DEFAULT_BASE).rstrip("/")


def _headers(config: dict[str, Any]) -> dict[str, str]:
    token = str(config.get("token") or "")
    if not token:
        raise ConnectorError("GitHub 令牌未配置")
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def _call(config: dict[str, Any], method: str, path: str, **kwargs: Any) -> Any:
    action = f"{method} {path}"
    try:
        result = await request_json(method, f"{_base(config)}{path}", headers=_headers(config), **kwargs)
    except Exception as exc:
        audit.record(_name(), action, False, str(exc))
        raise
    audit.record(_name(), action, True)
    return result


async def _repo_list(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    return await _call(config, "GET", "/user/repos", params={"per_page": int(args.get("per_page", 50))})


async def _file_read(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    owner = str(args["owner"])
    repo = str(args["repo"])
    path = str(args["path"]).lstrip("/")
    params = {"ref": str(args["ref"])} if args.get("ref") else {}
    data = await _call(config, "GET", f"/repos/{owner}/{repo}/contents/{path}", params=params)
    if isinstance(data, dict) and data.get("content"):
        try:
            data["decoded"] = base64.b64decode(data["content"]).decode("utf-8", "replace")
        except (ValueError, TypeError):
            pass
    return data


async def _file_write(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    owner = str(args["owner"])
    repo = str(args["repo"])
    path = str(args["path"]).lstrip("/")
    body: dict[str, Any] = {
        "content": base64.b64encode(str(args.get("content", "")).encode("utf-8")).decode("ascii"),
        "message": str(args.get("message") or "update via HaoYuan connector"),
    }
    if args.get("branch"):
        body["branch"] = str(args["branch"])
    if args.get("sha"):
        body["sha"] = str(args["sha"])
    else:
        try:
            existing = await _call(config, "GET", f"/repos/{owner}/{repo}/contents/{path}")
            if isinstance(existing, dict) and existing.get("sha"):
                body["sha"] = existing["sha"]
        except ConnectorError:
            pass
    return await _call(config, "PUT", f"/repos/{owner}/{repo}/contents/{path}", json=body)


async def _pr_create(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    owner = str(args["owner"])
    repo = str(args["repo"])
    body = {
        "title": str(args["title"]),
        "head": str(args["head"]),
        "base": str(args.get("base") or "main"),
        "body": str(args.get("body") or ""),
        "draft": bool(args.get("draft", False)),
    }
    return await _call(config, "POST", f"/repos/{owner}/{repo}/pulls", json=body)


async def _release_create(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    owner = str(args["owner"])
    repo = str(args["repo"])
    body = {
        "tag_name": str(args["tag_name"]),
        "name": str(args.get("name") or args["tag_name"]),
        "body": str(args.get("body") or ""),
        "target_commitish": str(args.get("target_commitish") or "main"),
        "draft": bool(args.get("draft", False)),
        "prerelease": bool(args.get("prerelease", False)),
    }
    return await _call(config, "POST", f"/repos/{owner}/{repo}/releases", json=body)


async def test(ctx) -> dict[str, Any]:
    config = _config()
    user = await _call(config, "GET", "/user")
    return {"ok": True, "login": (user or {}).get("login", ""), "message": "GitHub 连接成功"}


def register(ctx) -> None:
    global _PLUGIN_CTX
    _PLUGIN_CTX = ctx
    ctx.register_tool(
        ctx.ToolSpec(
            name="github.repo.list",
            description="列出当前 GitHub 账号可访问的仓库。",
            input_schema={
                "type": "object",
                "properties": {"per_page": {"type": "integer", "default": 50}},
            },
            readonly=True,
        ),
        _repo_list,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="github.file.read",
            description="读取 GitHub 仓库中的文件内容。",
            input_schema={
                "type": "object",
                "properties": {
                    "owner": {"type": "string"},
                    "repo": {"type": "string"},
                    "path": {"type": "string"},
                    "ref": {"type": "string"},
                },
                "required": ["owner", "repo", "path"],
            },
            readonly=True,
        ),
        _file_read,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="github.file.write",
            description="在 GitHub 仓库中创建或更新文件。",
            input_schema={
                "type": "object",
                "properties": {
                    "owner": {"type": "string"},
                    "repo": {"type": "string"},
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "message": {"type": "string"},
                    "branch": {"type": "string"},
                    "sha": {"type": "string"},
                },
                "required": ["owner", "repo", "path", "content"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _file_write,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="github.pr.create",
            description="在 GitHub 仓库创建 Pull Request。",
            input_schema={
                "type": "object",
                "properties": {
                    "owner": {"type": "string"},
                    "repo": {"type": "string"},
                    "title": {"type": "string"},
                    "head": {"type": "string"},
                    "base": {"type": "string"},
                    "body": {"type": "string"},
                    "draft": {"type": "boolean"},
                },
                "required": ["owner", "repo", "title", "head"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _pr_create,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="github.release.create",
            description="在 GitHub 仓库创建发行版。",
            input_schema={
                "type": "object",
                "properties": {
                    "owner": {"type": "string"},
                    "repo": {"type": "string"},
                    "tag_name": {"type": "string"},
                    "name": {"type": "string"},
                    "body": {"type": "string"},
                    "target_commitish": {"type": "string"},
                    "draft": {"type": "boolean"},
                    "prerelease": {"type": "boolean"},
                },
                "required": ["owner", "repo", "tag_name"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _release_create,
    )
