from __future__ import annotations

import asyncio
import json
import re
import time
from collections import deque

import httpx
from typing import Any
from urllib.parse import urlencode

from core import connector_audit as audit
from core import connector_vault as vault
from core.connector_http import ConnectorError, request_json

DEFAULT_DOMAIN = "open.feishu.cn"
DEFAULT_SCOPES = "wiki:wiki:readonly docx:document:readonly offline_access"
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


def _accounts_domain(config: dict[str, Any]) -> str:
    domain = _domain(config)
    if "larksuite" in domain:
        return "https://accounts.larksuite.com"
    if "feishu" in domain:
        return "https://accounts.feishu.cn"
    return domain


def _scopes(config: dict[str, Any]) -> str:
    return str(config.get("scopes") or DEFAULT_SCOPES).strip()


def _token_error(payload: dict[str, Any]) -> str:
    code = payload.get("code")
    if code in (None, 0, "0"):
        return ""
    detail = (
        payload.get("error_description")
        or payload.get("message")
        or payload.get("msg")
        or payload.get("error")
        or ""
    )
    return f"{code} {str(detail).strip()}".strip()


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
        raw=True,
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
        raw=True,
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
    app_id, app_secret = _credentials(config)
    try:
        data = await request_json(
            "POST",
            f"{_domain(config)}/open-apis/authen/v2/oauth/token",
            json={
                "grant_type": "refresh_token",
                "client_id": app_id,
                "client_secret": app_secret,
                "refresh_token": refresh,
            },
            raw=True,
        )
        payload = data or {}
        error = _token_error(payload)
        new_token = str(payload.get("access_token") or "")
        if error or not new_token:
            raise ConnectorError(f"刷新飞书用户令牌失败: {error or '缺少 access_token'}".strip())
    except Exception as exc:
        audit.record(_name(), "oauth.refresh", False, str(exc))
        raise ConnectorError(f"飞书授权已失效，请重新授权: {exc}") from exc
    updates = {
        "_user_access_token": new_token,
        "_refresh_token": str(payload.get("refresh_token") or refresh),
        "_user_expires_at": time.time() + int(payload.get("expires_in", 7200)),
    }
    if payload.get("scope"):
        updates["_scope"] = str(payload.get("scope"))
    vault.merge(_name(), updates)
    config.update(updates)
    audit.record(_name(), "oauth.refresh", True)
    return new_token


async def _access_token(config: dict[str, Any]) -> str:
    mode = str(config.get("_mode") or "oauth")
    if mode == "tenant":
        return await _tenant_token(config)
    return await _user_token(config)


def _unwrap(payload: Any) -> Any:
    if isinstance(payload, dict):
        code = payload.get("code")
        if code not in (None, 0, "0"):
            detail = payload.get("msg") or payload.get("message") or payload.get("error") or ""
            raise ConnectorError(f"飞书 API 错误 {code}: {detail}".strip())
        inner = payload.get("data")
        if isinstance(inner, (dict, list)):
            return inner
    return payload


async def _api(config: dict[str, Any], method: str, path: str, audit_enabled: bool = True, **kwargs: Any) -> Any:
    action = f"{method} {path}"
    try:
        headers = {"Authorization": f"Bearer {await _access_token(config)}"}
        result = await request_json(method, f"{_domain(config)}{path}", headers=headers, **kwargs)
        result = _unwrap(result)
    except Exception as exc:
        if audit_enabled:
            audit.record(_name(), action, False, str(exc))
        raise
    if audit_enabled:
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
    params: dict[str, Any] = {"page_size": int(args.get("page_size", 50))}
    if args.get("page_token"):
        params["page_token"] = str(args["page_token"])
    data = await _api(config, "GET", "/open-apis/wiki/v2/spaces", params=params)
    items = (data or {}).get("items") or []
    return {
        "spaces": [
            {
                "space_id": item.get("space_id"),
                "name": item.get("name"),
                "description": item.get("description"),
                "space_type": item.get("space_type"),
                "visibility": item.get("visibility"),
            }
            for item in items
        ],
        "has_more": bool((data or {}).get("has_more")),
        "page_token": str((data or {}).get("page_token") or ""),
    }


async def _wiki_nodes(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    space_id = str(args["space_id"])
    params: dict[str, Any] = {"page_size": int(args.get("page_size", 50))}
    if args.get("parent_node_token"):
        params["parent_node_token"] = str(args["parent_node_token"])
    if args.get("page_token"):
        params["page_token"] = str(args["page_token"])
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
                "has_child": bool(item.get("has_child")),
                "url": item.get("url"),
            }
            for item in items
        ],
        "has_more": bool((data or {}).get("has_more")),
        "page_token": str((data or {}).get("page_token") or ""),
    }




_FILLER_WORDS = (
    "我的", "飞书", "知识库", "文档", "内容", "资料", "请", "帮我", "帮忙",
    "查找", "搜索", "找一下", "寻找", "找", "查询", "看看", "读取", "阅读",
    "关于", "的", "是什么", "说了什么", "有哪些", "里面", "里", "中",
)


def _query_terms(query: str) -> tuple[str, list[str]]:
    raw = str(query or "").strip().lower()
    cleaned = raw
    for word in _FILLER_WORDS:
        cleaned = cleaned.replace(word, " ")
    cleaned = re.sub(r"[\s,，。；;、/|:：!?？\-]+", " ", cleaned).strip()
    terms: list[str] = []
    for candidate in [raw, cleaned, *cleaned.split()]:
        item = candidate.strip()
        if len(item) >= 2 and item not in terms:
            terms.append(item)
    parts = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", cleaned)
    for part in parts:
        if len(part) >= 2 and part not in terms:
            terms.append(part)
        if re.fullmatch(r"[\u4e00-\u9fff]+", part) and len(part) >= 3:
            for size in (2, 3):
                for index in range(0, len(part) - size + 1):
                    gram = part[index:index + size]
                    if gram not in terms:
                        terms.append(gram)
    return cleaned, terms


def _title_score(title: str, cleaned: str, terms: list[str]) -> int:
    text = str(title or "").lower()
    if not text:
        return 0
    score = 0
    compact = re.sub(r"[\s,，。；;、/|:：!?？\-]+", "", cleaned)
    if cleaned and cleaned in text:
        score += 100
    elif len(compact) >= 2 and compact in re.sub(r"[\s,，。；;、/|:：!?？\-]+", "", text):
        score += 80
    seen: set[str] = set()
    matched_terms = 0
    for term in terms:
        if term in seen or len(term) < 2:
            continue
        seen.add(term)
        if term not in text:
            continue
        if re.fullmatch(r"[0-9]+", term):
            if len(term) >= 4:
                score += 12
                matched_terms += 1
            elif len(term) >= 2:
                score += 4
                matched_terms += 1
            continue
        if re.fullmatch(r"[a-z]+", term) and len(term) < 3:
            continue
        score += 20 if len(term) >= 2 else 8
        matched_terms += 1
    if matched_terms >= 2:
        score += 15
    return score


_CACHE_TTL_SEC = 6 * 3600


def _cache_path():
    try:
        return vault.vault_dir() / "feishu_wiki_cache.json"
    except Exception:
        return None


def _load_cache() -> dict[str, Any]:
    path = _cache_path()
    if not path or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(data: dict[str, Any]) -> None:
    path = _cache_path()
    if not path:
        return
    try:
        data["updated"] = time.time()
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    except Exception:
        pass


async def _wiki_search(ctx, args: dict[str, Any]) -> Any:
    config = _config(ctx)
    query = str(args.get("query") or "").strip()
    if not query:
        raise ConnectorError("缺少搜索关键词 query")
    space_filter = str(args.get("space_id") or "").strip()
    try:
        limit = max(1, min(30, int(args.get("limit", 10))))
    except (TypeError, ValueError):
        limit = 10
    try:
        max_nodes = max(40, min(5000, int(args.get("max_nodes", 1200))))
    except (TypeError, ValueError):
        max_nodes = 1200
    try:
        request_budget = max(10, min(2000, int(args.get("max_requests", 130))))
    except (TypeError, ValueError):
        request_budget = 130
    cleaned, terms = _query_terms(query)
    cache = _load_cache()
    cache_fresh = bool(cache.get("spaces")) and (
        time.time() - float(cache.get("updated") or 0) < _CACHE_TTL_SEC
    )

    def cached_matches(node_map: dict[str, Any]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for sid, nodes in (node_map or {}).items():
            for item in nodes or []:
                if space_filter and str(item.get("space_id") or sid) != space_filter:
                    continue
                score = _title_score(str(item.get("title") or ""), cleaned, terms)
                if score > 0:
                    found.append({**item, "score": score})
        found.sort(
            key=lambda item: (
                -int(item.get("score") or 0),
                str(item.get("space_name") or ""),
                str(item.get("title") or ""),
            )
        )
        return found

    cached = cached_matches(cache.get("nodes") or {})
    if cache_fresh and (cached or cache.get("complete")):
        audit.record(_name(), "wiki.search", True, f"query={query} matches={len(cached)} cached=1")
        return {
            "query": query,
            "keywords": terms[:6],
            "spaces_scanned": len(cache.get("spaces") or []),
            "nodes_scanned": sum(len(v or []) for v in (cache.get("nodes") or {}).values()),
            "truncated": False,
            "cached": True,
            "failed_spaces": [],
            "matches": cached[:limit],
        }

    spaces: list[dict[str, Any]] = []
    if cache_fresh and cache.get("spaces"):
        spaces = list(cache.get("spaces") or [])
    else:
        page_token = ""
        while len(spaces) < 200:
            params: dict[str, Any] = {"page_size": 50}
            if page_token:
                params["page_token"] = page_token
            data = await _api(
                config, "GET", "/open-apis/wiki/v2/spaces", params=params, audit_enabled=False
            )
            spaces.extend((data or {}).get("items") or [])
            page_token = str((data or {}).get("page_token") or "")
            if not (data or {}).get("has_more") or not page_token:
                break
    deduped: dict[str, dict[str, Any]] = {}
    for item in spaces:
        sid = str(item.get("space_id") or "")
        if sid and sid not in deduped:
            deduped[sid] = {"space_id": sid, "name": str(item.get("name") or "")}
    spaces = list(deduped.values())
    if space_filter:
        spaces = [item for item in spaces if item["space_id"] == space_filter]
    spaces.sort(key=lambda sp: -_title_score(sp["name"], cleaned, terms))
    priority_ids = {sp["space_id"] for sp in spaces if _title_score(sp["name"], cleaned, terms) > 0}

    node_map: dict[str, list[dict[str, Any]]] = {
        sid: list(nodes or []) for sid, nodes in (cache.get("nodes") or {}).items()
    }
    budget = [max_nodes]
    requests_used = [0]
    truncated = False
    stopped_early = False
    failed_names: set[str] = set()
    scanned_total = 0
    matches: list[dict[str, Any]] = list(cached)
    seen_keys: set[tuple[str, str]] = set()
    for sid, nodes in node_map.items():
        for item in nodes:
            seen_keys.add((sid, str(item.get("node_token") or "")))
    queue: "deque[tuple[str, str, str, int, str]]" = deque()
    for space in spaces:
        queue.append((space["space_id"], space["name"], "", 0, ""))
    timeout = httpx.Timeout(30.0)
    limits = httpx.Limits(max_connections=16, max_keepalive_connections=16)

    async def fetch_nodes(client: httpx.AsyncClient, sid: str, params: dict[str, Any]):
        last_error: Exception | None = None
        for attempt in range(5):
            if requests_used[0] >= request_budget:
                return None
            requests_used[0] += 1
            try:
                return await _api(
                    config,
                    "GET",
                    f"/open-apis/wiki/v2/spaces/{sid}/nodes",
                    params=params,
                    audit_enabled=False,
                    client=client,
                )
            except Exception as exc:
                last_error = exc
                text = str(exc)
                if "99991400" in text or "frequency" in text.lower():
                    await asyncio.sleep(min(10.0, 1.5 * (attempt + 1)))
                    continue
                raise
        if last_error:
            raise last_error
        return None

    async def worker(client: httpx.AsyncClient) -> None:
        nonlocal truncated, scanned_total, stopped_early
        while queue and budget[0] > 0 and not stopped_early:
            sid, space_name, parent_token, depth, page = queue.popleft()
            params: dict[str, Any] = {"page_size": 50}
            if parent_token:
                params["parent_node_token"] = parent_token
            if page:
                params["page_token"] = page
            try:
                data = await fetch_nodes(client, sid, params)
            except Exception:
                failed_names.add(space_name or sid)
                continue
            if data is None:
                truncated = True
                queue.appendleft((sid, space_name, parent_token, depth, page))
                break
            items = (data or {}).get("items") or []
            for item in items:
                key = (sid, str(item.get("node_token") or ""))
                record = {
                    "space_id": sid,
                    "space_name": space_name,
                    "node_token": item.get("node_token"),
                    "obj_token": item.get("obj_token"),
                    "obj_type": item.get("obj_type"),
                    "title": str(item.get("title") or ""),
                    "parent_node_token": item.get("parent_node_token"),
                    "has_child": bool(item.get("has_child")),
                    "url": item.get("url"),
                }
                if key not in seen_keys:
                    seen_keys.add(key)
                    node_map.setdefault(sid, []).append(record)
                if budget[0] <= 0:
                    truncated = True
                    break
                budget[0] -= 1
                scanned_total += 1
                score = _title_score(record["title"], cleaned, terms)
                if score > 0:
                    matches.append({**record, "score": score})
                    if sid in priority_ids or len(matches) >= limit:
                        stopped_early = True
                if item.get("has_child") and depth < 5 and budget[0] > 0:
                    queue.append((sid, space_name, str(item.get("node_token") or ""), depth + 1, ""))
            next_page = str((data or {}).get("page_token") or "")
            if (data or {}).get("has_more") and next_page and budget[0] > 0 and not stopped_early:
                queue.append((sid, space_name, parent_token, depth, next_page))

    workers = max(1, min(4, len(queue)))
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        await asyncio.gather(*[worker(client) for _ in range(workers)])
    if (queue or budget[0] <= 0) and not stopped_early:
        truncated = True
    cache_nodes = {
        sid: list(nodes or [])[:500]
        for sid, nodes in node_map.items()
    }
    complete = bool(spaces) and not truncated and not stopped_early and not failed_names
    _save_cache({"spaces": spaces, "nodes": cache_nodes, "complete": complete})
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for item in matches:
        key = (str(item.get("space_id") or ""), str(item.get("node_token") or ""))
        current = unique.get(key)
        if current is None or int(item.get("score") or 0) > int(current.get("score") or 0):
            unique[key] = item
    ranked = sorted(
        unique.values(),
        key=lambda item: (
            -int(item.get("score") or 0),
            str(item.get("space_name") or ""),
            str(item.get("title") or ""),
        ),
    )
    audit.record(
        _name(),
        "wiki.search",
        True,
        f"query={query} matches={len(ranked)} nodes={scanned_total} requests={requests_used[0]}",
    )
    return {
        "query": query,
        "keywords": terms[:6],
        "spaces_scanned": max(0, len(spaces) - len(failed_names)),
        "nodes_scanned": scanned_total,
        "truncated": truncated,
        "failed_spaces": sorted(failed_names)[:5],
        "matches": ranked[:limit],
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
    data = await _api(config, "GET", "/open-apis/wiki/v2/spaces", params={"page_size": 1})
    spaces = (data or {}).get("items") or []
    return {"ok": True, "mode": str(config.get("_mode") or "oauth"), "spaces": len(spaces), "message": "飞书连接成功"}


async def oauth_start(ctx) -> dict[str, Any]:
    config = _config(ctx)
    app_id, _ = _credentials(config)
    redirect_uri = str(config.get("redirect_uri") or "").strip()
    if not redirect_uri:
        raise ConnectorError("请先填写 OAuth 回调地址 redirect_uri")
    query: dict[str, Any] = {
        "client_id": app_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": "haoyuan",
    }
    scopes = _scopes(config)
    if scopes:
        query["scope"] = scopes
    return {"authorize_url": f"{_accounts_domain(config)}/open-apis/authen/v1/authorize?{urlencode(query)}"}


async def oauth_callback(ctx, code: str, state: str = "") -> dict[str, Any]:
    config = _config(ctx)
    if not code:
        raise ConnectorError("缺少 OAuth code")
    app_id, app_secret = _credentials(config)
    body: dict[str, Any] = {
        "grant_type": "authorization_code",
        "client_id": app_id,
        "client_secret": app_secret,
        "code": code,
    }
    redirect_uri = str(config.get("redirect_uri") or "").strip()
    if redirect_uri:
        body["redirect_uri"] = redirect_uri
    data = await request_json(
        "POST",
        f"{_domain(config)}/open-apis/authen/v2/oauth/token",
        json=body,
        raw=True,
    )
    payload = data or {}
    error = _token_error(payload)
    token = str(payload.get("access_token") or "")
    if error or not token:
        detail = error or "缺少 access_token"
        audit.record(_name(), "oauth.token", False, detail)
        raise ConnectorError(f"飞书 OAuth 换取用户令牌失败: {detail}")
    updates: dict[str, Any] = {
        "_mode": "oauth",
        "_user_access_token": token,
        "_refresh_token": str(payload.get("refresh_token") or ""),
        "_user_expires_at": time.time() + int(payload.get("expires_in", 7200)),
        "_connected": True,
    }
    if payload.get("scope"):
        updates["_scope"] = str(payload.get("scope"))
    vault.merge(_name(), updates)
    audit.record(_name(), "oauth.token", True, f"scope={payload.get('scope') or ''}")
    return {"connected": True, "scope": str(payload.get("scope") or "")}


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
            name="feishu.wiki.search",
            description=(
                "按关键词搜索飞书知识库文档：遍历可访问的知识库空间和节点标题进行匹配，返回 space_id、node_token、"
                "obj_token、obj_type、title、url。用户用自然语言找飞书文档/知识库资料时优先调用本工具；"
                "query 填用户要查找的关键词（例如“年终总结”“日程2026-12”），不要要求用户提供文档 ID 或工具名。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "从用户需求中提取的关键词或文档标题"},
                    "space_id": {"type": "string", "description": "可选，限定某个知识库空间"},
                    "limit": {"type": "integer", "default": 10},
                    "max_nodes": {"type": "integer", "default": 600},
                },
                "required": ["query"],
            },
            readonly=True,
            timeout_s=180,
        ),
        _wiki_search,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="feishu.wiki.list",
            description="列出可访问的飞书知识库空间（支持 page_token 翻页）。",
            input_schema={
                "type": "object",
                "properties": {
                    "page_size": {"type": "integer", "default": 50},
                    "page_token": {"type": "string"},
                },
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
                    "page_token": {"type": "string"},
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
