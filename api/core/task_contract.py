"""Deterministic task contract: intent, effort tier, budgets and acceptance.

The runtime used to infer execution depth from scattered keyword booleans.
That made a plain research question look like a code-change + deploy task.
This module turns the user's request into one explicit contract:

    intent / deliverable / effort tier / budgets / allowed actions / acceptance

Rules are deterministic and cheap so they run before any model call.  The
contract is intentionally conservative: when the request is ambiguous we pick
the cheapest useful action (answer in chat) and let the caller escalate only
when the user asks for depth or an artifact explicitly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from core import intent as intent_mod

TIER_BUDGETS: dict[str, dict[str, Any]] = {
    # Instant reply: no workspace work, at most a tiny lookup.
    "T0": {
        "max_steps": 2,
        "max_tool_calls": 2,
        "max_web_fetch": 1,
        "max_wall_sec": 20,
        "max_prompt_tokens": 120_000,
        "max_cost_usd": 0.002,
    },
    # Quick answer / quick research: a few sources, never writes or deploys.
    "T1": {
        "max_steps": 12,
        "max_tool_calls": 8,
        "max_web_fetch": 4,
        "max_wall_sec": 150,
        "max_prompt_tokens": 600_000,
        "max_cost_usd": 0.006,
    },
    # Explicit deliverable: document/page/small change with verification.
    "T2": {
        "max_steps": 40,
        "max_tool_calls": 60,
        "max_web_fetch": 12,
        "max_wall_sec": 600,
        "max_prompt_tokens": 4_000_000,
        "max_cost_usd": 0.04,
    },
    # Deep research / full product build / deployment (explicit only).
    # 0 means "no fixed cap". Valuable long-horizon builds (24h+) are governed
    # by the repeat/no-progress guards instead of a fixed step/tool/wall budget.
    "T3": {
        "max_steps": 0,
        "max_tool_calls": 0,
        "max_web_fetch": 0,
        "max_wall_sec": 0,
        "max_prompt_tokens": 0,
        "max_cost_usd": 0,
    },
}

_WRITE_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "apply_patch",
        "multi_edit",
        "delete_path",
        "move_path",
        "write_text_file",
        "append_file",
        "web_scaffold",
        "run_shell",
        "git",
    }
)
_RESEARCH_TOOLS = frozenset({"system_info", "calculator", "now", "echo", "web_fetch"})

# Verbs that ask for an investigation of a topic rather than a code change.
_RESEARCH_REQUEST_RE = re.compile(
    r"调研|研究|综述|梳理|盘点|行业分析|技术选型|现状分析|趋势分析|对比分析|比较分析|"
    r"\b(?:survey|research|investigate|landscape|state\s+of)\b",
    re.I,
)
# Explicit depth markers: only these unlock deep research without an artifact.
_RESEARCH_DEPTH_RE = re.compile(
    r"深度|深入|系统性|系统调研|系统研究|全面调研|全面研究|全面分析|详尽|详细调研|详细研究|"
    r"多维度|综合性|综合调研|综合研究|白皮书|研报|调研报告|研究报告|可行性研究|"
    r"\b(?:in[-\s]?depth|comprehensive|deep\s+(?:research|dive|survey))\b",
    re.I,
)
# Explicit artifact request (report/file/page/site) turns research into a write task.
_RESEARCH_ARTIFACT_RE = re.compile(
    r"(?:写|编写|撰写|生成|输出|保存|导出|做成|制作|交付|设计|搭建|开发).{0,16}"
    r"(?:报告|文档|方案|页面|网页|站点|网站|html|htm|markdown|pdf|文件|表格|幻灯片|ppt|白皮书|"
    r"report|document|page|site|website)"
    r"|(?:报告|文档|方案|页面|网页|html|markdown|文件|report|document|page).{0,10}"
    r"(?:保存|输出|写到|写入|放到|存到|导出|生成|交付|save|write|output|export)",
    re.I,
)
# Research questions about the bound workspace are inspections, not web research.
_WORKSPACE_REF_RE = re.compile(
    r"这个仓库|该仓库|本仓库|这个项目|该项目|本项目|当前项目|仓库|项目代码|源码|代码库|工作区|"
    r"这个文件|当前目录|本地目录|本地文件|\.py\b|\.js\b|\.vue\b|\.ts\b|\.go\b|\.rs\b",
    re.I,
)
_DEPLOY_RE = re.compile(r"部署|上线|发布到|启动服务|启动服务器|deploy|hosting|serve\s+it", re.I)
# Old mutation heuristics are still reused for non-research code requests.
_ARTIFACT_NOUN_RE = re.compile(r"报告|文档|方案|页面|网页|站点|网站|html|markdown|pdf|文件|表格|白皮书", re.I)


@dataclass
class TaskContract:
    intent: str
    tier: str
    deliverable: str
    kind: str
    task_type: str
    level: str
    write_required: bool
    qa: bool
    inspect: bool
    casual: bool
    lite: bool
    research_mode: str
    doc_mode: bool
    allow_workspace_scan: bool
    allow_write: bool
    allow_shell: bool
    allow_deploy: bool
    output_targets: list[str] = field(default_factory=list)
    budgets: dict[str, Any] = field(default_factory=dict)
    acceptance: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "tier": self.tier,
            "deliverable": self.deliverable,
            "kind": self.kind,
            "task_type": self.task_type,
            "level": self.level,
            "write_required": self.write_required,
            "qa": self.qa,
            "inspect": self.inspect,
            "casual": self.casual,
            "lite": self.lite,
            "research_mode": self.research_mode,
            "doc_mode": self.doc_mode,
            "allow_workspace_scan": self.allow_workspace_scan,
            "allow_write": self.allow_write,
            "allow_shell": self.allow_shell,
            "allow_deploy": self.allow_deploy,
            "output_targets": list(self.output_targets),
            "budgets": dict(self.budgets),
            "acceptance": list(self.acceptance),
            "assumptions": list(self.assumptions),
            "reasons": list(self.reasons),
        }


def is_research_request(text: str) -> bool:
    value = (text or "").strip()
    if not value or not _RESEARCH_REQUEST_RE.search(value):
        return False
    return not _WORKSPACE_REF_RE.search(value)


def research_depth(text: str) -> str:
    """Return 'brief', 'deep' or '' for a research request."""
    value = (text or "").strip()
    if not is_research_request(value):
        return ""
    if _RESEARCH_DEPTH_RE.search(value):
        return "deep"
    return "brief"


def wants_artifact(text: str) -> bool:
    value = (text or "").strip()
    if _RESEARCH_ARTIFACT_RE.search(value):
        return True
    return bool(_DEPLOY_RE.search(value) or _ARTIFACT_NOUN_RE.search(value) and _MUTATION_VERB_RE.search(value))


_MUTATION_VERB_RE = re.compile(
    r"写|编写|撰写|生成|输出|保存|导出|做成|制作|交付|设计|搭建|开发|创建|新建|修改|修复|实现|"
    r"优化|改进|提升|改为|改回|加入|接入|替换|重写|改写|修正|完善|简化|精简|美化|调整|增强|适配|发布|删除|移除|"
    r"write|create|generate|build|make|optimize|optimise|improve|enhance|fix|refactor|rewrite|update|"
    r"modify|adjust|replace|add|edit|patch|deploy|clean|publish",
    re.I,
)


def is_deploy_request(text: str) -> bool:
    return bool(_DEPLOY_RE.search(text or ""))


_READONLY_BASE_TOOLS = frozenset(
    {
        "system_info",
        "list_dir",
        "read_file",
        "read_range",
        "grep",
        "glob",
        "search_symbol",
        "project_scan",
        "repo_map",
        "describe_image",
        "web_audit",
        "reference_digest",
        "reference_compare",
        "doc_consistency",
        "baseline_audit",
        "web_fetch",
        "calculator",
        "now",
        "echo",
        "ask_user",
    }
)


def allowed_tool_names(contract: TaskContract) -> set[str] | None:
    """Return the tool whitelist for a contract, or None for the agent default."""
    if contract.research_mode == "brief":
        return set(_RESEARCH_TOOLS)
    if contract.intent in ("chat", "qa_lookup"):
        return set(_RESEARCH_TOOLS)
    if not contract.allow_write:
        names = set(_READONLY_BASE_TOOLS)
        if contract.allow_shell:
            names.add("run_shell")
            names.add("run_shell_readonly")
            names.add("git")
        return names
    return None


def build_contract(
    text: str,
    *,
    workspace: str = "",
    output_target: dict[str, Any] | None = None,
    builder_session: bool = False,
    host_probe: bool = False,
    plan_active: bool = False,
) -> TaskContract:
    """Build the task contract for a user turn (pure function, no IO besides path parsing)."""
    value = (text or "").strip()
    output_mode = str((output_target or {}).get("mode") or "").strip().lower()
    output_task = output_mode in {"kb", "html"}
    targets = intent_mod.extract_output_targets(value, workspace) if workspace and value and not output_task else []
    target_is_doc = any(str(t).lower().endswith((".html", ".htm", ".md", ".txt", ".pdf")) for t in targets)
    deploy = is_deploy_request(value)
    level = intent_mod.estimate_complexity(value, plan_active)
    task_type = intent_mod.detect_task_type(value)
    kind = intent_mod.detect_kind(value)
    reasons: list[str] = []
    assumptions: list[str] = []

    if output_task:
        return TaskContract(
            intent="artifact_build",
            tier="T2",
            deliverable="reply_html" if output_mode == "html" else "reply_kb",
            kind=kind,
            task_type=task_type,
            level="normal",
            write_required=False,
            qa=False,
            inspect=False,
            casual=False,
            lite=False,
            research_mode="deep" if _RESEARCH_REQUEST_RE.search(value) else "",
            doc_mode=False,
            allow_workspace_scan=False,
            allow_write=False,
            allow_shell=False,
            allow_deploy=False,
            output_targets=[],
            budgets=dict(TIER_BUDGETS["T2"]),
            acceptance=["output_complete_in_reply"],
            reasons=["platform output target owns persistence; no workspace writes"],
        )

    if builder_session:
        tier = "T3" if level in ("normal", "complex") else "T2"
        return TaskContract(
            intent="artifact_build",
            tier=tier,
            deliverable="deploy" if deploy else "file",
            kind="dev",
            task_type="dev",
            level=level,
            write_required=True,
            qa=False,
            inspect=False,
            casual=False,
            lite=False,
            research_mode="deep" if _RESEARCH_REQUEST_RE.search(value) else "",
            doc_mode=intent_mod.wants_document_workflow(value, True, "dev", targets),
            allow_workspace_scan=True,
            allow_write=True,
            allow_shell=True,
            allow_deploy=deploy,
            output_targets=targets,
            budgets=dict(TIER_BUDGETS[tier]),
            acceptance=["deliverable_written"] + (["deploy_contract"] if deploy else []),
            reasons=["builder session keeps full build workflow"],
        )

    if intent_mod.is_casual_chat(value):
        qa = intent_mod.is_question(value) and not intent_mod.is_data_query(value)
        return TaskContract(
            intent="chat",
            tier="T0",
            deliverable="reply",
            kind="general",
            task_type="general",
            level="simple",
            write_required=False,
            qa=qa,
            inspect=False,
            casual=True,
            lite=True,
            research_mode="",
            doc_mode=False,
            allow_workspace_scan=False,
            allow_write=False,
            allow_shell=False,
            allow_deploy=False,
            output_targets=[],
            budgets=dict(TIER_BUDGETS["T0"]),
            acceptance=["answer_in_chat"],
            reasons=["casual conversation"],
        )

    # A live-host question ("服务器上装没装 nginx") is a read-only probe, but a
    # build/deploy task that merely mentions a host or server path
    # ("服务器路径：D:\\...", "在服务器上部署") must keep write/deploy rights.
    explicit_change = bool(
        deploy
        or _MUTATION_VERB_RE.search(value)
        or intent_mod._MUTATION_INTENT_RE.search(value)
        or intent_mod.needs_write(value, False, kind, bool(workspace))
    )
    if host_probe and not explicit_change:
        return TaskContract(
            intent="ops_inspect",
            tier="T1",
            deliverable="reply",
            kind="dev",
            task_type="dev",
            level="normal",
            write_required=False,
            qa=False,
            inspect=True,
            casual=False,
            lite=False,
            research_mode="",
            doc_mode=False,
            allow_workspace_scan=True,
            allow_write=False,
            allow_shell=True,
            allow_deploy=False,
            output_targets=[],
            budgets=dict(TIER_BUDGETS["T1"]),
            acceptance=["answer_in_chat"],
            reasons=["live host inspection question"],
        )

    research_mode = research_depth(value)
    if research_mode:
        artifact = bool(targets) or bool(_RESEARCH_ARTIFACT_RE.search(value))
        if research_mode == "brief" and not artifact:
            assumptions.append("默认按快速调研处理：直接回答并给出关键来源；如需深度调研或报告文件请明确说明。")
            return TaskContract(
                intent="research_brief",
                tier="T1",
                deliverable="reply_sources",
                kind="general",
                task_type="research",
                level="normal",
                write_required=False,
                qa=False,
                inspect=False,
                casual=False,
                lite=True,
                research_mode="brief",
                doc_mode=False,
                allow_workspace_scan=False,
                allow_write=False,
                allow_shell=False,
                allow_deploy=False,
                output_targets=[],
                budgets=dict(TIER_BUDGETS["T1"]),
                acceptance=["answer_in_chat", "no_workspace_writes", "sources_when_external"],
                assumptions=assumptions,
                reasons=["research request without explicit depth or artifact -> cheapest useful answer"],
            )
        # Deep research (explicit depth word) and/or a requested research artifact.
        write_required = artifact
        is_doc = write_required and (
            target_is_doc
            or bool(_RESEARCH_ARTIFACT_RE.search(value))
            or intent_mod.wants_document_workflow(value, True, kind, targets)
        )
        tier = "T3" if (deploy or (write_required and level == "complex" and bool(_DEPLOY_RE.search(value)))) else "T2"
        if write_required and level == "complex" and targets and any(str(t).lower().endswith((".html", ".htm")) for t in targets):
            tier = "T2"  # an explicit document target stays a bounded deliverable
        reasons.append("explicit depth/artifact research request")
        return TaskContract(
            intent="research_deep" if research_mode == "deep" else "artifact_build",
            tier=tier,
            deliverable="file" if write_required else "reply_sources",
            kind="dev" if write_required else "general",
            task_type="research",
            level=level,
            write_required=write_required,
            qa=False,
            inspect=False,
            casual=False,
            lite=False,
            research_mode="deep",
            doc_mode=bool(is_doc),
            allow_workspace_scan=bool(_WORKSPACE_REF_RE.search(value)),
            allow_write=write_required,
            allow_shell=write_required,
            allow_deploy=bool(deploy and write_required),
            output_targets=targets,
            budgets=dict(TIER_BUDGETS[tier]),
            acceptance=(
                ["deliverable_written"] if write_required else ["answer_in_chat", "sources_when_external"]
            )
            + (["deploy_contract"] if deploy and write_required else [])
            + (["no_workspace_writes"] if not write_required else []),
            assumptions=(
                []
                if write_required
                else ["未指定交付文件，默认直接在回复中给出深度调研结论与来源。"]
            ),
            reasons=reasons,
        )

    data = intent_mod.is_data_query(value)
    qa = bool(intent_mod.is_question(value) and not data)
    inspect = bool(intent_mod.is_information_request(value) and not data)
    # Existing write predicate, but never for explicit read-only inspection.
    write_required = False
    if not qa and not inspect and level != "simple":
        write_required = bool(intent_mod.needs_write(value, qa, kind, bool(workspace)))
    # Explicit imperative change verbs ("写个脚本", "做个页面", "创建 hello.txt",
    # plan documents) are real writes even when the prompt is short/simple.
    if not qa and not inspect and not intent_mod.read_only_requested(value):
        if intent_mod._MUTATION_INTENT_RE.search(value) or kind == "plan":
            write_required = True
    if targets and (target_is_doc or _ARTIFACT_NOUN_RE.search(value)):
        write_required = True
    if write_required and not intent_mod.has_explicit_work_evidence(value, targets):
        # Keyword-only hints (e.g. topic words like "开发/软件") must not grant
        # write/shell/workspace-scan permissions. Fall back to safe chat so the
        # model can answer or ask a clarifying question instead of scanning the
        # user's workspace.
        return TaskContract(
            intent="chat",
            tier="T0",
            deliverable="reply",
            kind="general",
            task_type="general",
            level="simple",
            write_required=False,
            qa=False,
            inspect=False,
            casual=True,
            lite=True,
            research_mode="",
            doc_mode=False,
            allow_workspace_scan=False,
            allow_write=False,
            allow_shell=False,
            allow_deploy=False,
            output_targets=[],
            budgets=dict(TIER_BUDGETS["T0"]),
            acceptance=["answer_in_chat"],
            assumptions=["未检测到明确的写文件/改代码证据，默认按对话处理，不扫描工作区也不写文件。"],
            reasons=["keyword-only write hint without explicit evidence -> safe chat"],
        )
    doc_mode = False
    if write_required:
        doc_mode = intent_mod.wants_document_workflow(value, write_required, kind, targets)
        if not doc_mode and target_is_doc:
            doc_mode = True
    allow_write = bool(write_required)
    allow_shell = bool(write_required or data or inspect)
    if write_required:
        tier = "T3" if (level == "complex" and not doc_mode) else "T2"
    elif inspect or data:
        tier = "T1"
        # Inspections and data questions still run bounded read-only loops; give
        # them the standard tool/time envelope instead of the tiny quick-reply one.
        budgets_for_tier = "T2"
    else:
        tier = "T1" if level != "simple" else "T0"
    if "budgets_for_tier" not in locals():
        budgets_for_tier = tier
    lite = False if (research_mode == "deep" or write_required and level == "complex") else True
    if data:
        lite = False
    deliverable = "file" if write_required else "reply"
    if write_required and deploy:
        deliverable = "deploy"
    intent_name = "code_change" if write_required else ("data_query" if data else ("qa_lookup" if qa else ("inspect" if inspect else "answer")))
    if kind == "plan" and write_required:
        intent_name = "artifact_build"
    acceptance = ["answer_in_chat"]
    if write_required:
        acceptance = ["deliverable_written"]
        if deploy:
            acceptance.append("deploy_contract")
    return TaskContract(
        intent=intent_name,
        tier=tier,
        deliverable=deliverable,
        kind=kind,
        task_type=task_type,
        level=level,
        write_required=write_required,
        qa=qa,
        inspect=inspect,
        casual=False,
        lite=lite,
        research_mode="deep" if (research_mode == "deep" and not write_required) else "",
        doc_mode=doc_mode,
        allow_workspace_scan=bool(workspace and not qa and (inspect or write_required or data)),
        allow_write=allow_write,
        allow_shell=allow_shell,
        allow_deploy=bool(deploy and write_required),
        output_targets=targets,
        budgets=dict(TIER_BUDGETS[budgets_for_tier]),
        acceptance=acceptance,
        assumptions=assumptions,
        reasons=reasons or ["standard workspace task"],
    )
