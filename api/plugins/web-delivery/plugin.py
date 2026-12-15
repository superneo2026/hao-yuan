from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from harness.sandbox import SafeWorkspace

KIT_DIR = Path(__file__).resolve().parent


def _kit_info() -> dict[str, Any]:
    templates = KIT_DIR / "templates"
    files = sorted(
        str(path.relative_to(templates)).replace("\\", "/")
        for path in templates.rglob("*")
        if path.is_file()
    )
    return {
        "name": "web-delivery",
        "templates_dir": str(templates),
        "files": files,
        "features": [
            "gzip + brotli compression with cached payloads",
            "immutable cache for hashed /assets, no-cache for HTML",
            "CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy",
            "SPA deep-link fallback and 404 for missing assets",
            "robots.txt and sitemap.xml",
            "text-wrap: balance hero to avoid single-character orphan lines",
            "gallery/lightbox/keyboard interaction template",
        ],
    }


def web_delivery_kit(ctx, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "info").strip().lower()
    if action in {"info", "list", "status"}:
        info = _kit_info()
        return "\n".join(
            [
                "Web Delivery Kit templates:",
                info["templates_dir"],
                *[f"- {item}" for item in info["files"]],
                "Use action=install with a target directory inside the workspace to copy the kit.",
            ]
        )
    if action == "install":
        workspace = SafeWorkspace(ctx.workspace)
        target = workspace.resolve(str(args.get("target") or "."))
        templates = KIT_DIR / "templates"
        copied = 0
        for source in sorted(templates.rglob("*")):
            if not source.is_file():
                continue
            rel = source.relative_to(templates)
            destination = target / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied += 1
        return f"installed Web Delivery Kit: {copied} files -> {workspace.relative(target)}"
    raise ValueError(f"unsupported action: {action}")


def register(ctx) -> None:
    ctx.add_skill_dir("skills")
    ctx.register_tool(
        ctx.ToolSpec(
            name="web_delivery_kit",
            description=(
                "Inspect or install the HaoYuan Web Delivery Kit (static server with gzip/br, "
                "CSP/security headers, immutable caching, SPA fallback, robots/sitemap and "
                "responsive Vue landing components with balanced headings)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["info", "install"], "default": "info"},
                    "target": {"type": "string", "default": "."},
                },
            },
            risk="high",
            side_effect="write",
            confirm=True,
            readonly=False,
        ),
        web_delivery_kit,
    )
