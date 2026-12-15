from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from harness.sandbox import SafeWorkspace

KIT_DIR = Path(__file__).resolve().parent

HIGHLIGHTS = [
    "KWS model manager: validates encoder/decoder/joiner onnx + tokens + keywords 你好豪源",
    "/api/health reports engines.kws.status=ready only when model files are complete",
    "client_msg_id protocol: optimistic user message merges with message.saved instead of duplicating",
    "pure white theme tokens (--bg: #ffffff), semantic h1 and responsive layout",
    "task panel for plan/tool/approval/delivery events",
    "selftest template with >=25 API/WS/ASR/TTS/dedup checks",
]


def realtime_voice_kit(ctx, args: dict[str, Any]) -> str:
    action = str(args.get("action") or "info").strip().lower()
    templates = KIT_DIR / "templates"
    if action in {"info", "list", "status"}:
        files = sorted(
            str(path.relative_to(templates)).replace("\\", "/")
            for path in templates.rglob("*")
            if path.is_file()
        )
        return "\n".join(
            [
                "Realtime Voice Kit templates:",
                str(templates),
                *[f"- {item}" for item in files],
                *[f"* {item}" for item in HIGHLIGHTS],
            ]
        )
    if action == "install":
        workspace = SafeWorkspace(ctx.workspace)
        target = workspace.resolve(str(args.get("target") or "."))
        copied = 0
        for source in sorted(templates.rglob("*")):
            if not source.is_file():
                continue
            destination = target / source.relative_to(templates)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied += 1
        return f"installed Realtime Voice Kit: {copied} files -> {workspace.relative(target)}"
    raise ValueError(f"unsupported action: {action}")


def register(ctx) -> None:
    ctx.add_skill_dir("skills")
    ctx.register_tool(
        ctx.ToolSpec(
            name="realtime_voice_kit",
            description=(
                "Inspect or install HaoYuan Realtime Voice Kit (KWS/ASR/TTS model manager, "
                "client_msg_id message dedup, white theme, event panels, selftest template)."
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
        realtime_voice_kit,
    )
