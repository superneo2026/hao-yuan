from __future__ import annotations

import time
from typing import Any

from core import connector_audit as audit
from core import connector_vault as vault
from core.connector_http import ConnectorError, request_json

DEFAULT_BASE = "https://qyapi.weixin.qq.com"
_TOKEN_CACHE: dict[str, dict[str, Any]] = {}
_PLUGIN_CTX = None


def _name() -> str:
    return _PLUGIN_CTX.name


def _config(ctx=None) -> dict[str, Any]:
    return vault.load(_name())


def _base(config: dict[str, Any]) -> str:
    return str(config.get("base_url") or DEFAULT_BASE).rstrip("/")


def _credentials(config: dict[str, Any]) -> tuple[str, str]:
    corpid = str(config.get("corpid") or "").strip()
    corpsecret = str(config.get("corpsecret") or "").strip()
    if not corpid or not corpsecret:
        raise ConnectorError("企业微信 CorpID / Secret 未配置")
    return corpid, corpsecret


async def _access_token(config: dict[str, Any]) -> str:
    corpid, corpsecret = _credentials(config)
    cache_key = f"{corpid}:{corpsecret[-6:]}"
    item = _TOKEN_CACHE.get(cache_key)
    if item and float(item.get("expires", 0)) > time.time() + 60:
        return str(item.get("token") or "")
    data = await request_json(
        "GET",
        f"{_base(config)}/cgi-bin/gettoken",
        params={"corpid": corpid, "corpsecret": corpsecret},
        raw=True,
    )
    token = str((data or {}).get("access_token") or "")
    if not token:
        raise ConnectorError(f"获取企业微信 access_token 失败: {(data or {}).get('errmsg', '')}")
    _TOKEN_CACHE[cache_key] = {"token": token, "expires": time.time() + int((data or {}).get("expires_in", 7200))}
    return token


async def _api(config: dict[str, Any], method: str, path: str, **kwargs: Any) -> Any:
    action = f"{method} {path}"
    try:
        params = dict(kwargs.pop("params", {}) or {})
        params["access_token"] = await _access_token(config)
        result = await request_json(method, f"{_base(config)}{path}", params=params, **kwargs)
        if isinstance(result, dict) and int(result.get("errcode", 0) or 0) != 0:
            raise ConnectorError(f"企业微信错误 {result.get('errcode')}: {result.get('errmsg', '')}")
    except Exception as exc:
        audit.record(_name(), action, False, str(exc))
        raise
    audit.record(_name(), action, True)
    return result


async def _message_send(ctx, args: dict[str, Any]) -> Any:
    config = _config()
    content = str(args.get("content") or "")
    body: dict[str, Any] = {
        "touser": str(args.get("touser") or "@all"),
        "msgtype": "text",
        "text": {"content": content},
    }
    agentid = str(args.get("agentid") or config.get("agentid") or "").strip()
    if agentid:
        body["agentid"] = int(agentid) if agentid.isdigit() else agentid
    return await _api(config, "POST", "/cgi-bin/message/send", json=body)


async def _webhook_send(ctx, args: dict[str, Any]) -> Any:
    config = _config()
    key = str(config.get("webhook_key") or "").strip()
    if not key:
        raise ConnectorError("企业微信群机器人 Webhook Key 未配置")
    content = str(args.get("content") or "")
    action = "POST /cgi-bin/webhook/send"
    try:
        result = await request_json(
            "POST",
            f"{_base(config)}/cgi-bin/webhook/send",
            params={"key": key},
            json={"msgtype": "text", "text": {"content": content}},
        )
        if isinstance(result, dict) and int(result.get("errcode", 0) or 0) != 0:
            raise ConnectorError(f"企业微信错误 {result.get('errcode')}: {result.get('errmsg', '')}")
    except Exception as exc:
        audit.record(_name(), action, False, str(exc))
        raise
    audit.record(_name(), action, True)
    return result


async def _user_get(ctx, args: dict[str, Any]) -> Any:
    config = _config()
    return await _api(config, "GET", "/cgi-bin/user/get", params={"userid": str(args["userid"])})


async def _user_list(ctx, args: dict[str, Any]) -> Any:
    config = _config()
    return await _api(
        config,
        "GET",
        "/cgi-bin/user/list",
        params={"department_id": str(args.get("department_id", 1)), "fetch_child": 1 if args.get("fetch_child", True) else 0},
    )


async def test(ctx) -> dict[str, Any]:
    config = _config()
    token = await _access_token(config)
    return {"ok": True, "message": "企业微信连接成功", "token": f"****{token[-4:]}"}


def register(ctx) -> None:
    global _PLUGIN_CTX
    _PLUGIN_CTX = ctx
    ctx.register_tool(
        ctx.ToolSpec(
            name="wecom.message.send",
            description="通过企业微信应用发送文本消息。",
            input_schema={
                "type": "object",
                "properties": {
                    "touser": {"type": "string"},
                    "content": {"type": "string"},
                    "agentid": {"type": "string"},
                },
                "required": ["content"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _message_send,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="wecom.webhook.send",
            description="通过企业微信群机器人 Webhook 发送文本消息。",
            input_schema={
                "type": "object",
                "properties": {"content": {"type": "string"}},
                "required": ["content"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _webhook_send,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="wecom.user.get",
            description="查询企业微信内部成员信息。",
            input_schema={
                "type": "object",
                "properties": {"userid": {"type": "string"}},
                "required": ["userid"],
            },
            readonly=True,
        ),
        _user_get,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="wecom.user.list",
            description="列出企业微信部门成员。",
            input_schema={
                "type": "object",
                "properties": {
                    "department_id": {"type": "integer", "default": 1},
                    "fetch_child": {"type": "boolean", "default": True},
                },
            },
            readonly=True,
        ),
        _user_list,
    )
