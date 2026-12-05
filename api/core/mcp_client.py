from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import httpx

from core.connector_http import ConnectorError, redact

PROTOCOL_VERSION = "2024-11-05"


def _merge_headers(config: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    extra = config.get("headers")
    if isinstance(extra, dict):
        headers.update({str(key): str(value) for key, value in extra.items()})
    return headers


def _parse_body(response: httpx.Response, request_id: int) -> Any:
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        payload = None
        for line in response.text.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk:
                continue
            try:
                data = json.loads(chunk)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("id") == request_id:
                payload = data
        if payload is None:
            raise ConnectorError("MCP 返回了无法解析的事件流")
        return payload
    try:
        return response.json()
    except ValueError as exc:
        raise ConnectorError(f"MCP 返回了无效的 JSON: {redact(response.text)[:300]}") from exc


def _unwrap(payload: Any) -> Any:
    if isinstance(payload, dict) and payload.get("error"):
        error = payload["error"]
        message = error.get("message") if isinstance(error, dict) else error
        raise ConnectorError(f"MCP 错误: {redact(message)}")
    if isinstance(payload, dict):
        return payload.get("result")
    return None


async def _http_rpc(config: dict[str, Any], requests: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    url = str(config.get("url") or "").strip()
    if not url:
        raise ConnectorError("MCP 缺少 url")
    headers = _merge_headers(config)
    results: dict[str, Any] = {}
    session_id = ""
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        for index, (method, params) in enumerate(requests):
            if session_id:
                headers["Mcp-Session-Id"] = session_id
            body = {"jsonrpc": "2.0", "id": index + 1, "method": method, "params": params}
            response = await client.post(url, headers=headers, json=body)
            if response.status_code >= 400:
                raise ConnectorError(f"MCP HTTP {response.status_code}: {redact(response.text)[:300]}")
            session_id = response.headers.get("mcp-session-id") or session_id
            payload = _parse_body(response, index + 1)
            results[method] = _unwrap(payload)
    return results


async def _stdio_rpc(config: dict[str, Any], requests: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    command = str(config.get("command") or "").strip()
    if not command:
        raise ConnectorError("MCP 缺少 command")
    args = [str(item) for item in (config.get("args") or [])]
    env = dict(os.environ)
    extra_env = config.get("env")
    if isinstance(extra_env, dict):
        env.update({str(key): str(value) for key, value in extra_env.items()})
    process = await asyncio.create_subprocess_exec(
        command,
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
    )
    results: dict[str, Any] = {}

    async def send(method: str, params: dict[str, Any], request_id: int | None) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            body["id"] = request_id
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(json.dumps(body).encode("utf-8") + b"\n")
        await process.stdin.drain()
        if request_id is None:
            return None
        while True:
            line = await asyncio.wait_for(process.stdout.readline(), timeout=20.0)
            if not line:
                raise ConnectorError("MCP stdio 进程提前退出")
            try:
                payload = json.loads(line.decode("utf-8").strip())
            except ValueError:
                continue
            if isinstance(payload, dict) and payload.get("id") == request_id:
                return _unwrap(payload)

    try:
        await send("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "haoyuan", "version": "1"},
        }, 1)
        await send("notifications/initialized", {}, None)
        index = 2
        for method, params in requests:
            results[method] = await send(method, params, index)
            index += 1
    finally:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
        await process.wait()
    return results


async def _rpc(config: dict[str, Any], requests: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    transport = str(config.get("transport") or "http").strip().lower()
    if transport in {"http", "streamable", "streamable-http", "sse"}:
        return await _http_rpc(config, requests)
    if transport == "stdio":
        return await _stdio_rpc(config, requests)
    raise ConnectorError(f"不支持的 MCP 传输方式: {transport}")


async def list_tools(config: dict[str, Any]) -> list[dict[str, Any]]:
    results = await _rpc(config, [("tools/list", {})])
    result = results.get("tools/list")
    tools = result.get("tools") if isinstance(result, dict) else None
    return [tool for tool in (tools or []) if isinstance(tool, dict)]


async def call_tool(config: dict[str, Any], name: str, arguments: dict[str, Any] | None = None) -> Any:
    results = await _rpc(config, [("tools/call", {"name": name, "arguments": arguments or {}})])
    return results.get("tools/call")
