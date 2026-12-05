from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode

from core import connector_audit as audit
from core import connector_vault as vault
from core.connector_http import ConnectorError, request_json

DEFAULT_DOMAIN = "open.feishu.cn"
_TOKEN_CACHE: dict[str, dict[str, Any]] = {}
_PLUGIN_CTX = None


def _name() -> str:
    return _PLUGIN_CTX.name


def _config(ctx=None) -> dict[str, Any]:
    return vault.load(_name())


def _domain(config: dict[str, Any]) -> str:
    domain = str(config.get("domain") or DEFAULT_DOMAIN).strip()
    if not domain.startswith(("http://", "https://")):
        domain = "https://" + domain
    return domain.rstrip("/")


def _credentials(config: dict[str, Any]) -> tuple[str, str]:
    app_id = str(config.get("app_id") or "").strip()
    app_secret = str(config.get("app_secret") or "").strip()
    if not app_id or not app_secret:
        raise ConnectorError("飞书 App ID / App Secret 未配置")
    return app_id, app_secret


def _cache_get(key: str) -> str:
    item = _TOKEN_CACHE.get(key)
    if item and float(item.get("expires", 0)) > time.time() + 60:
        return str(item.get("token") or "")
    return ""


def _cache_set(key: str, token: str, expires_in: int) -> str:
    _TOKEN_CACHE[key] = {"token": token, "expires": time.time() + max(60, expires_in)}
    return token


async def _tenant_token(config: dict[str, Any]) -> str:
    app_id, app_secret = _credentials(config)
    cache_key = f"tenant:{app_id}"
    cached = _cache_get(cache_key)
    if cached:
        return cached
    data = await request_json(
        "POST",
        f"{_domain(config)}/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
    )
    token = str((data or {}).get("tenant_access_token") or "")
    if not token:
        raise ConnectorError("获取飞书 tenant_access_token 失败")
    return _cache_set(cache_key, token, int((data or {}).get("expire", 7200)))


async def _app_token(config: dict[str, Any]) -> str:
    app_id, app_secret = _credentials(config)
    cache_key = f"app:{app_id}"
    cached = _cache_get(cache_key)
    if cached:
        return cached
    data = await request_json(
        "POST",
        f"{_domain(config)}/open-apis/auth/v3/app_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
    )
    token = str((data or {}).get("app_access_token") or "")
    if not token:
        raise ConnectorError("获取飞书 app_access_token 失败")
    return _cache_set(cache_key, token, int((data or {}).get("expire", 7200)))


async def _user_token(config: dict[str, Any]) -> str:
    token = str(config.get("_user_access_token") or "")
    expires = float(config.get("_user_expires_at") or 0)
    if token and (not expires or expires > time.time() + 60):
        return token
    refresh = str(config.get("_refresh_token") or "")
    if not refresh:
        raise ConnectorError("飞书授权已失效，请重新授权")
    try:
        app_token = await _app_token(config)
        data = await request_json(
            "POST",
            f"{_domain(config)}/open-apis/authen/v1/oidc/refresh_access_token",
            headers={"Authorization": f"Bearer {app_token}"},
            json={"grant_type": "refresh_token", "refresh_token": refresh},
        )
        payload = (data or {}).get("data") or data or {}
        new_token = str(payload.get("access_token") or "")
        if not new_token:
            raise ConnectorError("刷新飞书用户令牌失败")
    except Exception as exc:
        audit.record(_name(), "oauth.refresh", False, str(exc))
        raise ConnectorError("飞书授权已失效，请重新授权") from exc
    updates = {
        "_user_access_token": new_token,
        "_refresh_token": str(payload.get("refresh_token") or refresh),
        "_user_expires_at": time.time() + int(payload.get("expires_in", 7200)),
    }
    vault.merge(_name(), updates)
    config.update(updates)
    audit.record(_name(), "oauth.refresh", True)
    return new_token


async def _access_token(config: dict[str, Any]) -> str:
    mode = str(config.get("_mode") or "oauth")
    if mode == "tenant":
        return await _tenant_token(config)
    return await _user_token(config)


async def _api(config: dict[str, Any], method: str, path: str, **kwargs: Any) -> Any:
    action = f"{method} {path}"
    try:
        headers = {"Authorization": f"Bearer {await _access_token(config)}"}
        result = await request_json(method, f"{_domain(config)}{path}", headers=headers, **kwargs)
    except Exception as exc:
        audit.record(_name(), action, False, str(exc))
        raise
    audit.record(_name(), action, True)
    return result


async def _doc_read(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    doc_id = str(args["document_id"])
    data = await _api(config, "GET", f"/open-apis/docx/v1/documents/{doc_id}/raw_content")
    return {"document_id": doc_id, "content": (data or {}).get("content", ""), "raw": data}


async def _doc_create(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    body: dict[str, Any] = {"title": str(args.get("title") or "未命名文档")}
    if args.get("folder_token"):
        body["folder_token"] = str(args["folder_token"])
    data = await _api(config, "POST", "/open-apis/docx/v1/documents", json=body)
    document = (data or {}).get("document") or {}
    return {"document_id": document.get("document_id", ""), "title": document.get("title", ""), "raw": data}


async def _doc_append(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    doc_id = str(args["document_id"])
    text = str(args.get("text") or "")
    children = [
        {
            "block_type": 2,
            "text": {"elements": [{"text_run": {"content": text}}], "style": {}},
        }
    ]
    data = await _api(
        config,
        "POST",
        f"/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}/children",
        params={"document_revision_id": -1},
        json={"children": children, "index": int(args.get("index", 0))},
    )
    return {"document_id": doc_id, "appended": True, "raw": data}


async def _doc_update(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    doc_id = str(args["document_id"])
    block_id = str(args["block_id"])
    text = str(args.get("text") or "")
    body = {"update_text_elements": {"elements": [{"text_run": {"content": text}}]}}
    data = await _api(
        config,
        "PATCH",
        f"/open-apis/docx/v1/documents/{doc_id}/blocks/{block_id}",
        params={"document_revision_id": -1},
        json=body,
    )
    return {"document_id": doc_id, "block_id": block_id, "updated": True, "raw": data}


async def _doc_trash(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    doc_id = str(args["document_id"])
    data = await _api(config, "DELETE", f"/open-apis/drive/v1/files/{doc_id}", params={"type": "docx"})
    return {"document_id": doc_id, "trashed": True, "raw": data}


async def _wiki_list(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    data = await _api(
        config,
        "GET",
        "/open-apis/wiki/v2/spaces",
        params={"page_size": int(args.get("page_size", 50))},
    )
    items = (data or {}).get("items") or []
    return {"spaces": [{"space_id": item.get("space_id"), "name": item.get("name")} for item in items]}


async def _wiki_nodes(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    space_id = str(args["space_id"])
    params: dict[str, Any] = {"page_size": int(args.get("page_size", 50))}
    if args.get("parent_node_token"):
        params["parent_node_token"] = str(args["parent_node_token"])
    data = await _api(config, "GET", f"/open-apis/wiki/v2/spaces/{space_id}/nodes", params=params)
    items = (data or {}).get("items") or []
    return {
        "nodes": [
            {
                "node_token": item.get("node_token"),
                "obj_token": item.get("obj_token"),
                "obj_type": item.get("obj_type"),
                "title": item.get("title"),
                "parent_node_token": item.get("parent_node_token"),
            }
            for item in items
        ]
    }


async def _wiki_node_create(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    space_id = str(args["space_id"])
    body = {
        "obj_type": str(args.get("obj_type") or "docx"),
        "node_type": str(args.get("node_type") or "origin"),
        "title": str(args.get("title") or "未命名节点"),
    }
    if args.get("parent_node_token"):
        body["parent_node_token"] = str(args["parent_node_token"])
    data = await _api(config, "POST", f"/open-apis/wiki/v2/spaces/{space_id}/nodes", json=body)
    node = (data or {}).get("node") or {}
    return {"node_token": node.get("node_token", ""), "obj_token": node.get("obj_token", ""), "raw": data}


async def _wiki_node_delete(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    node_token = str(args["node_token"])
    info = await _api(
        config,
        "GET",
        "/open-apis/wiki/v2/spaces/get_node",
        params={"token": node_token, "obj_type": "wiki"},
    )
    node = (info or {}).get("node") or {}
    obj_token = str(node.get("obj_token") or "")
    obj_type = str(node.get("obj_type") or "docx")
    if not obj_token:
        raise ConnectorError("无法解析知识库节点对应的文档，删除失败")
    data = await _api(config, "DELETE", f"/open-apis/drive/v1/files/{obj_token}", params={"type": obj_type})
    return {"node_token": node_token, "obj_token": obj_token, "deleted": True, "raw": data}


async def connect(ctx, config: dict[str, Any]) -> dict[str, Any]:
    mode = str(config.get("_mode") or "oauth")
    if mode not in {"oauth", "tenant"}:
        raise ConnectorError("飞书接入模式必须是 oauth 或 tenant")
    return {"_mode": mode}


async def test(ctx) -> dict[str, Any]:
    config = _config(ctx)
    token = await _access_token(config)
    data = await request_json(
        "GET",
        f"{_domain(config)}/open-apis/wiki/v2/spaces",
        headers={"Authorization": f"Bearer {token}"},
        params={"page_size": 1},
    )
    spaces = (data or {}).get("items") or []
    return {"ok": True, "mode": str(config.get("_mode") or "oauth"), "spaces": len(spaces), "message": "飞书连接成功"}


async def oauth_start(ctx) -> dict[str, Any]:
    config = _config(ctx)
    app_id, _ = _credentials(config)
    redirect_uri = str(config.get("redirect_uri") or "").strip()
    if not redirect_uri:
        raise ConnectorError("请先填写 OAuth 回调地址 redirect_uri")
    query = urlencode({"app_id": app_id, "redirect_uri": redirect_uri, "state": "haoyuan"})
    return {"authorize_url": f"{_domain(config)}/open-apis/authen/v1/authorize?{query}"}


async def oauth_callback(ctx, code: str, state: str = "") -> dict[str, Any]:
    config = _config(ctx)
    if not code:
        raise ConnectorError("缺少 OAuth code")
    app_token = await _app_token(config)
    data = await request_json(
        "POST",
        f"{_domain(config)}/open-apis/authen/v1/oidc/access_token",
        headers={"Authorization": f"Bearer {app_token}"},
        json={"grant_type": "authorization_code", "code": code},
    )
    payload = (data or {}).get("data") or data or {}
    token = str(payload.get("access_token") or "")
    if not token:
        raise ConnectorError("飞书 OAuth 换取用户令牌失败")
    updates: dict[str, Any] = {
        "_mode": "oauth",
        "_user_access_token": token,
        "_refresh_token": str(payload.get("refresh_token") or ""),
        "_user_expires_at": time.time() + int(payload.get("expires_in", 7200)),
        "_connected": True,
    }
    vault.merge(_name(), updates)
    return {"connected": True}


def register(ctx) -> None:
    global _PLUGIN_CTX
    _PLUGIN_CTX = ctx
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.doc.read",
            description="读取飞书文档内容。",
            input_schema={
                "type": "object",
                "properties": {"document_id": {"type": "string"}},
                "required": ["document_id"],
            },
            readonly=True,
        ),
        _doc_read,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.doc.create",
            description="新建飞书文档。",
            input_schema={
                "type": "object",
                "properties": {"title": {"type": "string"}, "folder_token": {"type": "string"}},
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _doc_create,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.doc.append",
            description="向飞书文档追加一段文本。",
            input_schema={
                "type": "object",
                "properties": {
                    "document_id": {"type": "string"},
                    "text": {"type": "string"},
                    "index": {"type": "integer"},
                },
                "required": ["document_id", "text"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _doc_append,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.doc.update",
            description="更新飞书文档中某个文本块的内容。",
            input_schema={
                "type": "object",
                "properties": {
                    "document_id": {"type": "string"},
                    "block_id": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["document_id", "block_id", "text"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _doc_update,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.doc.trash",
            description="将飞书文档移入回收站（删除）。",
            input_schema={
                "type": "object",
                "properties": {"document_id": {"type": "string"}},
                "required": ["document_id"],
            },
            readonly=False,
            side_effect="irreversible",
            risk="high",
            confirm=True,
        ),
        _doc_trash,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.wiki.list",
            description="列出可访问的飞书知识库空间。",
            input_schema={
                "type": "object",
                "properties": {"page_size": {"type": "integer", "default": 50}},
            },
            readonly=True,
        ),
        _wiki_list,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.wiki.nodes",
            description="列出飞书知识库空间下的节点。",
            input_schema={
                "type": "object",
                "properties": {
                    "space_id": {"type": "string"},
                    "parent_node_token": {"type": "string"},
                    "page_size": {"type": "integer", "default": 50},
                },
                "required": ["space_id"],
            },
            readonly=True,
        ),
        _wiki_nodes,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.wiki.node.create",
            description="在飞书知识库空间创建节点。",
            input_schema={
                "type": "object",
                "properties": {
                    "space_id": {"type": "string"},
                    "title": {"type": "string"},
                    "parent_node_token": {"type": "string"},
                    "obj_type": {"type": "string"},
                    "node_type": {"type": "string"},
                },
                "required": ["space_id", "title"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _wiki_node_create,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.wiki.node.delete",
            description="删除飞书知识库节点（通过删除其底层文档）。",
            input_schema={
                "type": "object",
                "properties": {"node_token": {"type": "string"}},
                "required": ["node_token"],
            },
            readonly=False,
            side_effect="irreversible",
            risk="high",
            confirm=True,
        ),
        _wiki_node_delete,
    )
