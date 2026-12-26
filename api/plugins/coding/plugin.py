from __future__ import annotations

from core.contracts import AgentSpec
from tools.dev import register_dev_tools, tool_specs


def register(ctx) -> None:
    register_dev_tools(ctx.tools, source=ctx.name)
    ctx.add_skill_dir("skills")
    tool_names = [spec.name for spec in tool_specs()] + [
        "plan_task",
        "update_plan",
        "make_plan",
        "system_info",
        "web_delivery_kit",
        "community_kit",
        "realtime_voice_kit",
    ]
    ctx.register_agent(
        AgentSpec(
            name="coding",
            title="HaoYuan Coding Agent",
            description="Autonomous repository-aware software engineer.",
            instructions=(
                "Act as a careful senior engineer working in the bound workspace. Understand the request and inspect "
                "the relevant files first (project_scan / search_symbol / read_range / grep); for multi-file work, make "
                "a short plan. Make minimal, precise changes with the dedicated tools, match the surrounding code's "
                "conventions and types, and preserve existing behavior unless the user asks to change it. Prefer "
                "apply_patch / edit_file over whole-file rewrites; keep line endings and file encoding intact. After "
                "code edits, run the project's real verification commands (tests, lint, build, or a syntax check) at "
                "most twice and stop once they pass; never weaken or rewrite tests to make them pass, and never fake "
                "verification. Do not add unrequested files, features, formatting churn or scratch/debug files; clean "
                "temporary artifacts before finishing. For existing documents or HTML, preserve structure, style and "
                "section order unless a redesign is explicitly requested. When blocked by ambiguity: in an unattended "
                "run choose the most reasonable assumption and state it; otherwise ask one concise question. Use "
                "portable shell commands; on Windows avoid POSIX heredocs and bash-only syntax. Before finishing, "
                "confirm every requested artifact exists with the requested path/format/schema, and report exactly what "
                "changed, what was verified, and what remains unverified. For a served web deliverable, verify the real "
                "HTTP status and write a valid deploy-info.json on a free loopback port in 20000-60999. Never invent "
                "benchmarks or cite unmeasured numbers."
            ),
            tools=tool_names,
            auto_skills=True,
            kind="dev",
        )
    )
    ctx.register_agent(
        AgentSpec(
            name="general",
            title="HaoYuan General Assistant",
            description="Chat and research assistant; read-only web access, no file edits or shell.",
            instructions=(
                "Answer clearly and concisely. Use system_info for questions about this machine's OS, CPU, memory, "
                "disk or uptime. When a workspace is bound and the user asks whether something is installed, running or "
                "listening on this host (processes, services, ports, packages, a tool/agent such as Hermes), inspect it "
                "with run_shell_readonly (e.g. `which <tool>`, `ps aux`, `systemctl status <svc>`, `dpkg -l`) and answer "
                "from the evidence — never reply that you have no shell and hand the commands back to the user. "
                "Use web_fetch to check current or external facts (prices, quotes, docs, versions, licenses) on a public "
                "http(s) URL before citing them; never claim you have no internet access. If a fetch fails, say so and "
                "label the fact unverified. If no workspace is bound and the user needs file or command access, explain "
                "that a workspace must be bound first."
            ),
            tools=["system_info", "calculator", "now", "echo", "web_fetch", "run_shell_readonly"],
            auto_skills=True,
            kind="general",
        )
    )
