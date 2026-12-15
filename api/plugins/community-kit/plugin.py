from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from harness.sandbox import SafeWorkspace

KIT_DIR = Path(__file__).resolve().parent


def _files() -> list[str]:
    templates = KIT_DIR / "templates"
    return sorted(
        str(path.relative_to(templates)).replace("\\", "/")
        for path in templates.rglob("*")
        if path.is_file()
    )


def community_kit(ctx, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "info").strip().lower()
    if action in {"info", "list", "status"}:
        return "\n".join(
            [
                "Full-stack Community Kit templates:",
                str(KIT_DIR / "templates"),
                *[f"- {item}" for item in _files()],
                "Features: register/login/HMAC token, PBKDF2 password hash, RBAC, posts, replies, "
                "likes, favorites, notifications, accept best reply, edit/delete, admin moderation, "
                "search/tags/pagination/profile/leaderboard, responsive Vue view and pytest flow.",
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
            destination = target / source.relative_to(templates)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied += 1
        return f"installed Full-stack Community Kit: {copied} files -> {workspace.relative(target)}"
    raise ValueError(f"unsupported action: {action}")


def register(ctx) -> None:
    ctx.add_skill_dir("skills")
    ctx.register_tool(
        ctx.ToolSpec(
            name="community_kit",
            description=(
                "Inspect or install HaoYuan Full-stack Community Kit (FastAPI + SQLite + Vue "
                "template with auth/RBAC, posts/replies/likes/favorites/notifications/accept/"
                "moderation/search/profile/leaderboard and tests)."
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
        community_kit,
    )
