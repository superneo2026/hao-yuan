from __future__ import annotations

from typing import Any

from core import connector_runtime as runtime


async def _list_connectors(ctx, args: dict[str, Any]) -> Any:
    official = [
        {
            "name": item["name"],
            "title": item["title"],
            "scope": item["scope"],
            "category": item["category"],
            "configured": item["configured"],
            "tools": item.get("tools", []),
        }
        for item in runtime.list_connectors()
    ]
    custom = [
        {
            "name": item["name"],
            "title": item["title"],
            "scope": "custom",
            "type": item["type"],
            "actions": item["actions"],
            "configured": item["configured"],
        }
        for item in runtime.list_custom()
    ]
    return {"official": official, "custom": custom}


async def _mcp_tools(ctx, args: dict[str, Any]) -> Any:
    name = str(args.get("connector") or "").strip()
    if not name:
        raise ValueError("connector 必填")
    return await runtime.mcp_custom_tools(name)


async def _mcp_call(ctx, args: dict[str, Any]) -> Any:
    name = str(args.get("connector") or "").strip()
    tool = str(args.get("tool") or "").strip()
    if not name or not tool:
        raise ValueError("connector 和 tool 必填")
    arguments = args.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise ValueError("arguments 必须是对象")
    return await runtime.mcp_custom_call(name, tool, arguments)


async def _invoke(ctx, args: dict[str, Any]) -> Any:
    name = str(args.get("connector") or "").strip()
    action = str(args.get("action") or "").strip()
    params = args.get("params") or {}
    if not name or not action:
        raise ValueError("connector 和 action 必填")
    if not isinstance(params, dict):
        raise ValueError("params 必须是对象")
    return await runtime.invoke_custom(name, action, params)


def register(ctx) -> None:
    ctx.register_tool(
        ctx.ToolSpec(
            name="connector.list",
            description="列出已安装的连接器（官方与自定义）及其状态。",
            input_schema={"type": "object", "properties": {}},
            readonly=True,
        ),
        _list_connectors,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="connector.mcp.tools",
            description="列出某个 MCP 自定义连接器可用的工具。",
            input_schema={
                "type": "object",
                "properties": {"connector": {"type": "string"}},
                "required": ["connector"],
            },
            readonly=True,
        ),
        _mcp_tools,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="connector.mcp.call",
            description="调用某个 MCP 自定义连接器的工具。",
            input_schema={
                "type": "object",
                "properties": {
                    "connector": {"type": "string"},
                    "tool": {"type": "string"},
                    "arguments": {"type": "object"},
                },
                "required": ["connector", "tool"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _mcp_call,
    )
    ctx.register_tool(
        ctx.ToolSpec(
            name="connector.invoke",
            description="调用自定义连接器（HTTP 或 MCP）的某个 action。",
            input_schema={
                "type": "object",
                "properties": {
                    "connector": {"type": "string"},
                    "action": {"type": "string"},
                    "params": {"type": "object"},
                },
                "required": ["connector", "action"],
            },
            readonly=False,
            side_effect="write",
            risk="medium",
            confirm=True,
        ),
        _invoke,
    )
