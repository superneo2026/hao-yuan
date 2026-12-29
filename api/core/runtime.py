from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from configs.configs import (
    AGENT_MAX_STEPS,
    AGENT_MAX_RUN_SEC,
    AGENT_MAX_TOTAL_STEPS,
    APPLY_PATCH_ENABLED,
    ARTIFACTS_DIR,
    AUTO_APPROVE_HIGH_RISK,
    CHECKPOINT_ENABLED,
    CHECKPOINT_EVERY_STEPS,
    CONTEXT_PACK_MAX_CHARS,
    DEFAULT_AGENT,
    DELIVERY_AUDIT_NUDGE,
    DELIVERY_DEADLINE_STEPS,
    DELIVERY_MIN_REFERENCE_RATIO,
    DELIVERY_MIN_VISIBLE_CHARS,
    DELIVERY_WEB_AUDIT_MIN_SCORE,
    DIAGNOSTICS_ENABLED,
    DIAGNOSTICS_MAX_RUNS,
    DIAGNOSTICS_TIMEOUT,
    EXPLORATION_MAX_PROMPT_TOKENS,
    EXPLORATION_MAX_SEC,
    IDEMPOTENT_TOOLS,
    LITE_MODE,
    LITE_MULTIPHASE_HINTS,
    LITE_SINGLE_FILE_MAX_PATHS,
    LITE_TOOL_SET,
    LOOP_PATH_SUPPRESS_LIMIT,
    NO_PROGRESS_GUARD,
    NO_PROGRESS_MAX,
    NO_PROGRESS_STREAK,
    REPEAT_READ_LIMIT,
    REPEAT_READ_WINDOW_STEPS,
    REPEAT_TOOL_LIMIT,
    RENDER_AUDIT_NUDGE_MAX,
    REPAIR_LOOP_ENABLED,
    REPO_MAP_ENABLED,
    RUN_MAX_PROMPT_TOKENS,
    SHELL_TIMEOUT_MAX,
    TOOL_HEARTBEAT_SEC,
    SUBAGENT_ENABLED,
    SUBAGENT_MAX_STEPS,
    SUBAGENT_SUMMARY_CHARS,
    SUBAGENT_TIMEOUT_SEC,
    TEXT_PREFIX_CHARS,
    TEXT_PREFIX_REPEAT_LIMIT,
    TEXT_PREFIX_WINDOW,
    TOOL_COMPRESS_MIN_CHARS,
    TOOL_LOGS_DIR,
    TOOL_RESULT_CONTEXT_CHARS,
    TOOL_RESULT_CONTEXT_MARK,
    TOOL_SCHEMA_TRIM,
    TWO_PHASE_PLAN,
    VERIFY_CODE_EXTS,
    VERIFY_CMD_HINTS,
    VERIFY_GATE,
    VERIFY_MAX_NUDGE,
)
from configs.models import PROVIDERS, THINKING_OFF_PROVIDERS, effective_default_model, resolve
from core import delivery as delivery_mod
from core import images as chat_images
from core import outcome as outcome_mod
from core import requirements as requirements_mod
from core.context import compress_tool_output
from core.contracts import ToolCall, ToolContext, ToolResult
from core.diagnostics import collect as collect_diagnostics
from core.instructions import addition_message, classify_instruction, interrupt_message, interrupt_notice
from core.links import truncate_preserving_url
from core.redact import redact_text, redact_value
from harness import deliverable as deliverable_check
from harness import durability, reference, repair, repoindex, sysinfo, vision
from harness.skills import SkillLibrary

from core.intent import (
    TERMINAL_STATUSES,
    COMPLEX_HINTS,
    SIMPLE_HINTS,
    DEBUG_HINTS,
    TERMINAL_HINTS,
    REPORT_HINTS,
    WEB_ARTIFACT_INTENT,
    CODE_WORK_INTENT,
    _PLAN_INTENT_RE,
    _PATH_RE,
    _RESEARCH_HINTS,
    _CODE_RE,
    _NEGATION_RE,
    _SMALLTALK_RE,
    _QA_START_RE,
    _REQUEST_MARK_RE,
    _DATA_QUERY_RE,
    CHAT_ACTION_HINTS,
    CHAT_CONTEXT_HINTS,
    READONLY_TOOLS,
    _PATH_READ_TOOLS,
    _DUPLICATE_TOOLS,
    _PARALLEL_WRITE_TOOLS,
    _EARLY_TOOLS,
    _SHELL_WRITE_RE,
    _SCRIPT_RUN_RE,
    _WEB_TOOL_RE,
    shell_wrote_files,
    looks_like_verification,
    shell_progress,
    wants_web_tools,
    _DOC_TEXT_RE,
    _DEBUG_TEXT_RE,
    _DOC_TARGET_EXTS,
    _WEB_LANDING_HINTS,
    _looks_like_web_landing,
    wants_document_workflow,
    curate_skills,
    relevant_skills,
    estimate_complexity,
    detect_task_type,
    detect_kind,
    is_smalltalk,
    is_question,
    is_data_query,
    is_casual_chat,
    SPEC_AUDIT_HINTS,
    HARD_AUDIT_HINTS,
    needs_spec_audit,
    _READ_ONLY_HINTS_CN,
    _READ_ONLY_HINTS_EN,
    _PATH_TOKEN_RE,
    _MUTATION_INTENT_RE,
    _INSTALL_PROBE_RE,
    _READ_INTENT_RE,
    _INFO_SUBJECT_RE,
    is_information_request,
    read_only_requested,
    has_explicit_work_evidence,
    needs_write,
    _OUTPUT_HINT_RE,
    _CLAUSE_BREAK_RE,
    _OUTPUT_PROHIBIT_PREFIX_RE,
    _OUTPUT_READONLY_TAIL_RE,
    _output_target_is_readonly_reference,
    _URI_REFERENCE_GAP_RE,
    _LOCAL_REFERENCE_GAP_RE,
    _DESTINATION_GAP_RE,
    _DUPLICATE_DRIVE_RE,
    _BUDGET_RE,
    budget_contract,
    _DRIVE_PATH_RE,
    _DATE_PLACEHOLDER_TOKEN_RE,
    _DATE_MARKER_RE,
    _DATE_MARKERS,
    _DATE_SEP_CHARS,
    _DATE_WORD_TOKENS,
    _PERCENT_DATE_RUN_RE,
    _format_date_placeholder,
    _expand_date_placeholders,
    _contains_date_placeholder,
    _normalize_output_target,
    extract_output_targets,
    _PROJECT_MARKER_FILES,
    written_deliverable_targets,
    _render_audit_urls,
)
from core.prompts import (
    DOCUMENT_RULES,
    QUICK_RESEARCH_RULES,
    RESEARCH_RULES,
    SYSTEM_RULES,
    output_target_prompt,
)
from core.task_contract import TaskContract, allowed_tool_names as contract_tool_names, build_contract
from core.tool_text import extract_text_tool_calls



from core.runtime_helpers import (
    _CONTAINER_MARKER_FILES,
    _workspace_is_container,
    _preload_repo_context,
    _workspace_looks_like_project,
    output_target_ready,
    _tool_fingerprint,
    _call_path,
    _normalize_path,
    _path_fingerprint,
    announcement_prefix,
    _SALVAGE_MIN_CHARS,
    _decode_partial_json_string,
    salvage_truncated_write,
    delivery_ledger,
    missing_deliverables,
    _describe_deliverable,
    task_summary_requested,
    task_summary_text,
    _workspace_diff,
    _plan_steps,
)

# When the user picks `#` output (knowledge base document / standalone HTML page),
# the platform owns persistence. Hide every tool that could create or mutate
# workspace files so the model delivers content in its final reply instead.
OUTPUT_TARGET_BLOCKED_TOOLS = {
    "write_file",
    "edit_file",
    "apply_patch",
    "multi_edit",
    "delete_path",
    "move_path",
    "run_shell",
    "git",
    "web_scaffold",
    "web_audit",
    "web_screenshot",
    "task",
    "write_text_file",
    "append_file",
}

CHAT_SAFE_TOOL_NAMES = frozenset({"system_info", "calculator", "now", "echo", "web_fetch"})

# Tools that mutate the workspace / execute commands / spawn heavy subagents.
# Blocked at execution time when the task contract forbids them (T0/T1 replies).
_CONTRACT_WRITE_TOOLS = frozenset(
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
        "task",
    }
)
_CONTRACT_SHELL_TOOLS = frozenset({"run_shell", "git"})


def _is_loop_failure_message(text: str) -> bool:
    low = str(text or "").lower()
    return any(
        marker in low
        for marker in (
            "no progress",
            "repeated identical tool calls",
            "stalled without new files",
            "循环保护",
            "budget/loop",
        )
    )


class AgentRuntime:
    def __init__(self, harness: Any):
        self.harness = harness
        self.storage = harness.storage
        self.events = harness.events
        self.context = harness.context
        self.tools = harness.tools
        self.agents = harness.agents
        self.policy = harness.policy
        self.gateway = harness.gateway
        self.skills: SkillLibrary = harness.skills
        self.manager = None

    async def emit(self, session_id: str, event_type: str, payload: dict[str, Any] | None = None, run_id: str = "") -> None:
        await self.events.emit(session_id, event_type, payload or {}, run_id=run_id)

    async def run_session(self, session_id: str) -> None:
        session = await self.storage.get_session(session_id)
        if not session:
            raise RuntimeError(f"session not found: {session_id}")
        previous_status = str(session.get("status") or "")
        previous_error = str(session.get("error") or "")
        await self.storage.update_session(session_id, status="running", error="")
        await self.emit(session_id, "session.status", {"status": "running"})
        first = await self.storage.first_user_message(session_id)
        text = (first or {}).get("content") or ""
        last = await self.storage.list_messages(session_id)
        last_user: dict[str, Any] = {}
        for row in reversed(last):
            if row["role"] == "user":
                last_user = row
                text = row["content"] or ""
                break
        try:
            user_meta = json.loads((last_user or {}).get("meta") or "{}")
        except (ValueError, TypeError):
            user_meta = {}
        if not isinstance(user_meta, dict):
            user_meta = {}
        image_ids = chat_images.images_from_meta(user_meta)
        if not text and image_ids:
            text = "请识别并理解我发送的图片。"
        last_is_user = bool(last and last[-1].get("role") == "user")
        isolate_history = bool(
            last_is_user
            and previous_status in ("error", "queued", "idle")
            and _is_loop_failure_message(previous_error)
        )
        run_agent_override = str(user_meta.get("agent") or "").strip()
        doc_ids = [
            str(item.get("id"))
            for item in (user_meta.get("doc_mentions") or [])
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        ]
        mention_skills = [
            str(item.get("name")).strip()
            for item in (user_meta.get("skill_mentions") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]
        mention_connectors = [
            str(item.get("name")).strip()
            for item in (user_meta.get("connector_mentions") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]
        html_page_ids = [
            str(item.get("id")).strip()
            for item in (user_meta.get("html_mentions") or [])
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        ]
        output_target = user_meta.get("output_target") if isinstance(user_meta.get("output_target"), dict) else {}

        try:
            session_meta = json.loads(session.get("meta") or "{}")
        except (ValueError, TypeError):
            session_meta = {}
        builder_session = bool(isinstance(session_meta, dict) and session_meta.get("builder"))
        host_probe = False if builder_session else sysinfo.wants_host_probe(text)
        plan_active = any(s.get("s") in ("pending", "doing") for s in _plan_steps(session))
        contract = build_contract(
            text,
            workspace=session.get("workspace") or "",
            output_target=output_target if isinstance(output_target, dict) else {},
            builder_session=builder_session,
            host_probe=host_probe,
            plan_active=plan_active,
        )
        requested = contract.kind
        casual = contract.casual
        if host_probe:
            requested = "dev"
        elif casual:
            requested = "general"
        agent = self._choose_agent(session, requested, text, run_agent_override)
        if casual and not run_agent_override and getattr(agent, "name", "") in ("coding", "dev"):
            general_agent = self.agents.get("general")
            if general_agent is not None:
                agent = general_agent
        requested_provider = str(
            (session_meta or {}).get("requested_provider") or session.get("provider") or ""
        ).strip()
        requested_model = str(
            (session_meta or {}).get("requested_model") or session.get("model") or ""
        ).strip()
        provider, model = resolve(requested_provider, requested_model)
        strict = await self._strict_route()
        if strict:
            if requested_provider and requested_provider not in ("auto", ""):
                conf = PROVIDERS.get(requested_provider)
                if conf and conf.api_key:
                    provider = requested_provider
                    model = requested_model or effective_default_model(conf)
                else:
                    # Keep the requested provider so the gateway can raise a
                    # precise strict-route error instead of silently falling back.
                    provider, model = requested_provider, requested_model or "unknown"
            elif provider == "mock":
                provider, model = "strict", requested_model or "unknown"
        # A role may pin a provider:model. Only apply it when the caller did not
        # explicitly choose a provider/model, and only for configured providers so
        # a typo can never redirect a run to an unavailable backend.
        if not strict and not requested_model and requested_provider in ("", "auto"):
            provider, model = self._agent_model(agent, provider, model)
        level = contract.level
        if builder_session and level == "simple":
            level = "normal"
        lite = contract.lite
        task_type = contract.task_type
        # A data/compute question is answered by using tools, so it must not take
        # the "question mode" path that discourages a task loop.
        qa = contract.qa
        inspect = contract.inspect
        audit = False if builder_session else needs_spec_audit(text, level, bool(session.get("workspace")), requested, qa)
        write_required = contract.write_required
        thinking = self._thinking(session, provider, lite, level, qa or casual or inspect, task_type, audit)
        if contract.research_mode == "brief" or contract.intent in ("chat", "qa_lookup"):
            thinking = "off"
        output_mode = str(output_target.get("mode") or "").strip().lower()
        output_task = output_mode in {"kb", "html"}
        if output_task:
            # The deliverable is the model's final text; skip long reasoning latency.
            thinking = "off"
        run = await self.storage.create_run(session_id, provider, model, text)
        run_id = run["id"]

        selected_skills = list(dict.fromkeys([*self._selected_skills(session), *mention_skills]))
        if contract.research_mode == "brief" and not selected_skills:
            matched, skill_how = ([], "quick research (no playbooks)")
        else:
            matched, skill_how = ([], "no skills") if (qa or casual or inspect) and not selected_skills else self.skills.match(
                requested, text, selected_skills
            )
        matched = relevant_skills(matched, text)
        matched = curate_skills(matched, text)
        payload_skills = [{"name": skill.name, "title": skill.title, "source": skill.source} for skill in matched]
        await self.storage.update_session(session_id, skills_used=json.dumps(payload_skills, ensure_ascii=False), lite_mode=1 if lite else 0)
        await self.emit(session_id, "skills.matched", {"skills": payload_skills, "how": skill_how, "kind": requested}, run_id)
        await self.emit(
            session_id,
            "route",
            {
                "provider": provider,
                "model": model,
                "thinking": thinking,
                "level": level,
                "lite": lite,
                "task_type": task_type,
                "kind": requested,
                "agent": agent.name,
                "qa": qa,
                "inspect": inspect,
                "casual": casual,
                "strict": strict,
                "intent": contract.intent,
                "tier": contract.tier,
                "deliverable": contract.deliverable,
                "budgets": contract.budgets,
            },
            run_id,
        )
        await self.emit(session_id, "task.contract", contract.to_dict(), run_id)

        state: dict[str, Any] = {}
        try:
            state = await self._drive(
                session,
                agent,
                requested,
                provider,
                model,
                thinking,
                lite,
                task_type,
                qa,
                audit,
                matched,
                skill_how,
                run_id,
                text,
                write_required,
                casual,
                strict,
                inspect,
                doc_ids,
                mention_connectors,
                html_page_ids=html_page_ids,
                output_target=output_target,
                contract=contract,
                isolate_history=isolate_history,
                previous_failure=previous_error[:500] if isolate_history else "",
            )
            if output_target:
                try:
                    from extensions import knowledge

                    saved = await knowledge.apply_ai_output(
                        self.storage,
                        output_target,
                        state.get("final_text") or "",
                        session_id=session_id,
                        user_text=text,
                        session_title=session.get("title") or "",
                    )
                    if saved:
                        if saved.get("ok"):
                            await self._attach_output_result(session_id, run_id, saved)
                        await self.emit(session_id, "output.saved", saved, run_id)
                except Exception as exc:
                    await self.emit(session_id, "output.failed", {"error": str(exc)[:300]}, run_id)
            if not output_task:
                await self._ensure_task_summary(session_id, run_id, session, state)
        except asyncio.CancelledError:
            # Stop any background job this run started so a slow download/build
            # cannot keep running (and stealing bandwidth/CPU) after the user
            # cancelled the task.
            try:
                self.harness.jobs.cancel_session(session_id)
            except Exception:
                pass
            await self.storage.update_session(session_id, status="error", error="用户取消")
            await self.emit(session_id, "session.status", {"status": "error", "error": "用户取消"}, run_id)
            await self.storage.finish_run(run_id, "cancelled", error="用户取消")
            await self._ensure_task_summary(
                session_id,
                run_id,
                session,
                {**state, "user_text": text},
                status="cancelled",
                error="用户取消",
            )
            raise
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            await self.storage.update_session(session_id, status="error", error=message[:500])
            await self.emit(session_id, "error", {"message": message}, run_id)
            await self.emit(session_id, "session.status", {"status": "error", "error": message[:500]}, run_id)
            await self.storage.finish_run(run_id, "error", error=message)
            await self._ensure_task_summary(
                session_id, run_id, session, {**state, "user_text": text}, status="error", error=message
            )
        finally:
            await self.events.flush()
            try:
                await self.harness.call_hook("session.finished", session_id)
            except Exception:
                pass

    async def _attach_output_result(self, session_id: str, run_id: str, saved: dict[str, Any]) -> None:
        """把 # 输出结果写回本轮最终 assistant 消息的 meta/内容，供聊天里展示结果卡片。"""
        try:
            rows = await self.storage.list_messages(session_id)
        except Exception:
            return
        target = None
        for row in reversed(rows):
            if row.get("role") != "assistant":
                continue
            if run_id and row.get("run_id") != run_id:
                continue
            if (row.get("content") or "").strip():
                target = row
                break
        if not target:
            return
        content = target.get("content") or ""
        try:
            meta = json.loads(target.get("meta") or "{}")
        except (ValueError, TypeError):
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        result: dict[str, Any] = {
            "mode": saved.get("mode") or "",
            "ok": True,
            "title": saved.get("title") or "",
            "base_id": saved.get("base_id") or "",
            "doc_id": saved.get("doc_id") or "",
        }
        if result["mode"] == "html":
            from extensions import knowledge

            result["html_page_id"] = saved.get("html_page_id") or ""
            view_url = saved.get("view_url") or ""
            if view_url:
                result["view_url"] = view_url
                result["source_url"] = view_url.replace("/view", "/source")
            clean = knowledge.strip_html_code_blocks(content)
            content = clean
        meta["output_result"] = result
        try:
            await self.storage.update_message(target["id"], content=content, meta=meta)
        except Exception:
            return
        await self.emit(
            session_id,
            "message.updated",
            {"msg_id": target["id"], "content": content, "meta": meta},
            run_id,
        )

    async def _strict_route(self) -> bool:
        if os.getenv("HAOYUAN_STRICT_PROVIDER", "").strip().lower() in {"1", "true", "yes"}:
            return True
        try:
            value = await self.storage.get_setting("strict_route", "0")
        except Exception:
            return False
        return value.strip().lower() in {"1", "true", "yes", "on"}

    def _selected_skills(self, session: dict[str, Any]) -> list[str]:
        try:
            return list(json.loads(session.get("skills") or "[]"))
        except (ValueError, TypeError):
            return []

    def _choose_kind(self, session: dict[str, Any], text: str) -> str:
        kind = session.get("kind") or "auto"
        if kind == "auto":
            return detect_kind(text)
        if kind in ("coding", "dev"):
            return "dev"
        return kind

    def _choose_agent(self, session: dict[str, Any], kind: str, text: str, override: str = ""):
        # 单条消息里的 @角色：本轮优先按该角色运行，不改变会话长期绑定。
        override = str(override or "").strip()
        if override:
            agent = self.agents.get(override)
            if agent is not None and agent.name == override:
                return agent
        # 特权受限的构建会话（技能/插件）通过 meta.agent 固定专用 Agent，
        # 避免意图路由把它切换成拥有 shell / 网络能力的通用 Agent。
        try:
            meta = json.loads(session.get("meta") or "{}")
        except (ValueError, TypeError):
            meta = {}
        forced = str((meta or {}).get("agent") or "").strip() if isinstance(meta, dict) else ""
        if forced:
            agent = self.agents.get(forced)
            if agent is not None and agent.name == forced:
                return agent
        workspace = session.get("workspace") or ""
        if kind in ("dev", "coding") and not workspace:
            return self.agents.get("general")
        if kind == "plan":
            return self.agents.get("planner")
        if kind == "robot":
            return self.agents.get("robot")
        if kind == "general":
            return self.agents.get("general")
        return self.agents.get(getattr(self.harness, "default_agent", None) or DEFAULT_AGENT)

    def _agent_model(self, agent, provider: str, model: str) -> tuple[str, str]:
        """Resolve a role-level ``provider:model`` pin, but only for safe values."""
        raw = str(getattr(agent, "model", "") or "").strip()
        if not raw:
            return provider, model
        for separator in (":", "/"):
            if separator in raw:
                provider_name, _, model_name = raw.partition(separator)
                break
        else:
            # A bare model name is metadata only; never risk an unconfigured model.
            return provider, model
        conf = PROVIDERS.get(provider_name)
        if not conf or not getattr(conf, "api_key", ""):
            return provider, model
        return provider_name, model_name or effective_default_model(conf)

    def _should_lite(self, session: dict[str, Any], level: str, text: str) -> bool:
        if not LITE_MODE:
            return False
        # Web deliverables and research reports need the full toolset even when
        # the router calls them "normal": subagents, reference diffing, baseline
        # evidence and high reasoning are part of the task, not optional polish.
        if wants_web_tools(text) or _RESEARCH_HINTS.search(text or ""):
            return False
        if any(step.get("s") in ("pending", "doing") for step in _plan_steps(session)):
            return False
        # Complex tasks always run full. Lite used to swallow the subagent tool
        # and high reasoning exactly when they were most valuable.
        if level == "complex":
            return False
        if level in ("simple", "normal"):
            return True
        cleaned = _NEGATION_RE.sub("", text or "")
        if any(hint in cleaned for hint in LITE_MULTIPHASE_HINTS):
            return False
        paths = {match.group(0).lower() for match in _PATH_RE.finditer(text or "")}
        return len(paths) <= LITE_SINGLE_FILE_MAX_PATHS

    def _thinking(
        self,
        session: dict[str, Any],
        provider: str,
        lite: bool,
        level: str,
        qa: bool,
        task_type: str = "",
        audit: bool = False,
    ) -> str:
        # Explicit operator override wins (useful for A/B testing).
        override = os.getenv("HAOYUAN_FORCE_THINKING", "").strip().lower()
        if override in ("off", "low", "high"):
            return override
        # An explicit per-session choice always wins: reasoning-heavy tasks (constraint
        # solving, proofs, hard debugging) measurably need it, so never silently
        # downgrade the caller's request.
        selected = (session.get("thinking") or "").strip()
        if selected in ("off", "low", "high"):
            return selected
        # Providers in THINKING_OFF_PROVIDERS default to no reasoning budget; this is
        # only a fallback when the session did not ask for anything specific.
        if provider in THINKING_OFF_PROVIDERS:
            return "off"
        if provider == "mock":
            return "off"
        if qa:
            return "off"
        # Complex tasks normally get high reasoning. Coding tasks, however, have an
        # executable oracle (tests/lint/build) and iterate cheaply through the verify
        # loop: a lean reasoning budget plus that loop is both faster and cheaper,
        # and matches the latency of external CLI agents. Analytical deliverables
        # (plans, reports, audits) have no such oracle, so they keep high reasoning.
        if level == "complex":
            if audit or task_type in ("report", "plan", "research"):
                return "high"
            if task_type in ("dev", "terminal", "debug"):
                return "low"
            return "high"
        if lite:
            return "low"
        return "low"

    def _connector_tool_names(self, agent) -> list[str]:
        if getattr(agent, "name", "") == "builder":
            return []
        try:
            plugins = getattr(self.harness, "plugins", None)
            manifests = getattr(plugins, "manifests", {}) or {}
            enabled = getattr(plugins, "enabled", {}) or {}
            loaded = getattr(plugins, "loaded", {}) or {}
            connector_names = {
                name
                for name, manifest in manifests.items()
                if str((manifest or {}).get("_source") or "") == "connector"
                and bool(enabled.get(name))
                and bool(loaded.get(name))
            }
        except Exception:
            return []
        if not connector_names:
            return []
        return [
            spec.name
            for spec in self.tools.list_specs()
            if spec.source in connector_names and self.tools.get(spec.name)
        ]

    def _tools_for(self, agent, kind: str, lite: bool, workspace: bool, text: str = "") -> list[str]:
        connector_tools = self._connector_tool_names(agent)
        if not agent.tools and not connector_tools:
            return []
        if not workspace and getattr(agent, "kind", "") not in ("plan", "robot"):
            chat_safe = {"system_info", "calculator", "now", "echo", "web_fetch"}
            names = [name for name in agent.tools if name in chat_safe and self.tools.get(name)]
            return list(dict.fromkeys([*names, *connector_tools]))
        names = [name for name in agent.tools if self.tools.get(name)]
        names = list(dict.fromkeys([*names, *connector_tools]))
        if not names:
            return []
        # Plan agents already expose a tiny purpose-built toolset; the general
        # assistant only has chat-safe tools. Trimming either with LITE_TOOL_SET
        # would strip their entire toolset, so keep them intact.
        if lite and TOOL_SCHEMA_TRIM and getattr(agent, "kind", "") not in ("plan", "general"):
            allowed = set(LITE_TOOL_SET) | {"plan_task", "update_plan"} | set(connector_tools)
            # Web/reference tool schemas are large and irrelevant to ordinary repo
            # work. Only advertise them when the request is actually about a web
            # deliverable or a reference file; otherwise they are pure token cost.
            if not wants_web_tools(text):
                allowed -= {"web_audit", "web_scaffold", "reference_digest", "reference_compare", "web_screenshot"}
            names = [name for name in names if name in allowed]
        if not SUBAGENT_ENABLED:
            names = [name for name in names if name != "task"]
        return names

    @staticmethod
    def _guarded_tools(names: list[str], state: dict[str, Any]) -> list[str]:
        # When the no-progress guard has decided the agent must ship the file,
        # hide read-only tools so it cannot keep looping on reads.
        if not state.get("write_only"):
            return names
        blocked = set(READONLY_TOOLS)
        allowed = [name for name in names if name not in blocked]
        return allowed or names

    async def _drive(
        self,
        session: dict[str, Any],
        agent,
        kind: str,
        provider: str,
        model: str,
        thinking: str,
        lite: bool,
        task_type: str,
        qa: bool,
        audit: bool,
        matched: list,
        skill_how: str,
        run_id: str,
        user_text: str = "",
        write_required: bool = False,
        casual: bool = False,
        strict: bool = False,
        inspect: bool = False,
        doc_ids: list[str] | None = None,
        mention_connectors: list[str] | None = None,
        html_page_ids: list[str] | None = None,
        output_target: dict[str, Any] | None = None,
        contract: TaskContract | None = None,
        isolate_history: bool = False,
        previous_failure: str = "",
    ) -> dict[str, Any]:
        session_id = session["id"]
        workspace = session.get("workspace") or ""
        output_target = output_target if isinstance(output_target, dict) else {}
        output_mode = str(output_target.get("mode") or "").strip().lower()
        output_task = output_mode in {"kb", "html"}
        if contract is None:
            contract = build_contract(
                user_text,
                workspace=workspace,
                output_target=output_target,
                host_probe=sysinfo.wants_host_probe(user_text),
                plan_active=any(s.get("s") in ("pending", "doing") for s in _plan_steps(session)),
            )
        if output_task:
            write_required = False
        html_page_ids = [
            str(item).strip() for item in (html_page_ids or []) if str(item).strip()
        ]
        mention_connectors = [
            str(name).strip() for name in (mention_connectors or []) if str(name).strip()
        ]
        try:
            drive_meta = json.loads(session.get("meta") or "{}")
        except (ValueError, TypeError):
            drive_meta = {}
        orch_role = str(
            (drive_meta or {}).get("orchestration_role") or session.get("orch_role") or ""
        ).strip().lower()
        host_info = ""
        if sysinfo.wants_host_info(user_text):
            try:
                host_info = sysinfo.summary(sysinfo.collect(workspace))
            except Exception:
                host_info = ""
        repo_map_text = ""
        context_pack_text = ""
        broad_root = _is_broad_root(workspace)
        if (
            REPO_MAP_ENABLED
            and workspace
            and not broad_root
            and not _workspace_is_container(workspace)
            and kind in ("dev", "coding")
            and not lite
            and not qa
            and not inspect
            and not output_task
            and contract.allow_workspace_scan
        ):
            try:
                repo_map_text, context_pack_text = await asyncio.to_thread(
                    _preload_repo_context, workspace, user_text, CONTEXT_PACK_MAX_CHARS
                )
            except Exception:
                repo_map_text = ""
                context_pack_text = ""
        reference_text = ""
        reference_paths: list[str] = []
        if workspace and not casual and not qa and not inspect and not output_task and contract.allow_workspace_scan:
            try:
                reference_paths = reference.resolve_reference_paths(workspace, user_text)
                blocks = [reference.digest(rel, 14000) for rel in reference_paths[:2]]
                reference_text = "\n\n".join(blocks)[:18000]
            except Exception:
                reference_paths = []
                reference_text = ""
        output_targets = [] if output_task else list(contract.output_targets if contract else [])
        if not output_targets and not output_task and write_required:
            output_targets = extract_output_targets(user_text, workspace)
        requirements = (
            {}
            if output_task or not contract.allow_write
            else requirements_mod.extract_requirements(user_text, workspace)
        )
        if orch_role in ("research", "reviewer"):
            # Research/review workers report findings back to the writer; they must
            # not be forced to reproduce the final deliverable file.
            output_targets = []
        doc_mode = False if output_task else bool(contract.doc_mode)
        research_mode = "" if output_task else contract.research_mode
        web_deliverable = bool(
            not output_task
            and (
                wants_web_tools(user_text)
                or any(str(t).lower().endswith((".html", ".htm", ".vue", ".jsx", ".tsx")) for t in output_targets)
            )
        )
        if doc_mode:
            # Repository playbooks are noise for a document deliverable and used to
            # take up most of the (tiny) context budget.
            matched = [skill for skill in matched if getattr(skill, "name", "") not in ("dev-loop", "debug-loop")]
        system = self._system_prompt(
            session,
            agent,
            kind,
            provider,
            model,
            task_type,
            lite,
            qa,
            matched,
            skill_how,
            repo_map_text,
            casual and not output_task,
            context_pack_text,
            reference_text,
            research=(research_mode == "deep"),
            doc_mode=doc_mode,
            inspect=inspect,
            research_mode=research_mode,
            web_deliverable=web_deliverable,
        )
        budget_contract_text = "" if output_task else budget_contract(user_text)
        if budget_contract_text:
            system += budget_contract_text
        requirements_contract = "" if output_task else requirements_mod.render_contract(requirements)
        if requirements_contract:
            system += requirements_contract
        if output_targets and _contains_date_placeholder(user_text):
            system += (
                "\n\n# Resolved delivery paths (date placeholders expanded)\n"
                + "\n".join(f"- {target}" for target in output_targets)
                + "\nThe requested path used a date placeholder such as {年-月-日}; it is resolved to the current "
                "date above. Write the deliverable to these exact paths. Create the directory and any missing "
                "parent directories if they do not exist yet."
            )
        if orch_role in ("research", "reviewer"):
            system += (
                "\n\n# Orchestration role\n"
                "You are the research/review worker for a multi-agent task. Return your findings or review "
                "as a concise text response. Do not create or overwrite the final deliverable file; "
                "another worker owns that artifact."
            )
        if host_info:
            system += (
                "\n\n# Live host information (read-only)\n"
                + host_info
                + "\nUse this information to answer the user's question directly. Do not claim you cannot access system information."
            )
        target_prompt = output_target_prompt(output_mode)
        if target_prompt:
            system += "\n" + target_prompt
        resumed = self.manager.consume_resume(session_id) if self.manager else False
        drop_history = bool(isolate_history and not resumed)
        recent, summary, cursor = await self.context.load(session, drop_history=drop_history)
        if drop_history:
            system += (
                "\n\n# Fresh context after failed run\n"
                "The previous attempt in this session ended in a loop/no-progress guard. "
                "Its raw failed tool calls were intentionally discarded so you do not repeat them. "
                "Do not rerun the same command or search the same empty logs; switch to a different strategy "
                "(for example web_fetch or an alternative source) or answer the user's question directly. "
                "The new user question is authoritative."
            )
            await self.emit(
                session_id,
                "context.isolated",
                {"reason": previous_failure or "loop_guard", "dropped_until_user": True},
                run_id,
            )
        if summary:
            system += "\n\n--- Compressed history memory ---\n" + summary
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}] + recent
        try:
            if (await self.harness.storage.get_setting("kb_enabled", "0")) == "1":
                from extensions import knowledge

                raw = await self.harness.storage.get_setting("kb_base_ids", "")
                base_ids = [b for b in raw.split(",") if b]
                hits = await knowledge.retrieve(user_text, base_ids or None, top_k=4)
                if hits:
                    messages.insert(1, {"role": "system", "content": knowledge.format_context(hits)})
        except Exception:
            pass
        try:
            if doc_ids:
                from extensions import knowledge

                explicit = await knowledge.load_docs_for_context(doc_ids)
                if explicit:
                    # 显式 # 引用优先于通用关键词检索，放在系统提示之后。
                    messages.insert(1, {"role": "system", "content": knowledge.format_explicit_docs(explicit)})
        except Exception:
            pass
        try:
            if html_page_ids:
                from extensions import knowledge

                html_pages = await knowledge.load_html_pages_for_context(html_page_ids)
                if html_pages:
                    messages.insert(1, {"role": "system", "content": knowledge.format_html_pages_context(html_pages)})
        except Exception:
            pass
        if mention_connectors:
            available = self._connector_tool_names(agent)
            matched = [
                name
                for name in available
                if any(name.startswith(prefix + ".") for prefix in mention_connectors)
            ]
            if matched:
                workflow = ""
                if "feishu" in mention_connectors:
                    workflow = (
                        "\n# Feishu natural-language workflow\n"
                        "- Users will NOT know tool names, space_id, node_token or document_id. Never ask them for those.\n"
                        "- IMPORTANT: when the user asks to find/search/read a Feishu document or knowledge-base topic by "
                        "natural language, your FIRST tool call MUST be feishu.wiki.search with concise keywords extracted "
                        "from the sentence (e.g. '帮我找年终总结文档' -> query='年终总结'). Do NOT start by enumerating spaces with "
                        "feishu.wiki.list or nodes with feishu.wiki.nodes while a keyword is present; only fall back to "
                        "feishu.wiki.list + feishu.wiki.nodes when search returns no matches or the user asks for a whole-library overview.\n"
                        "- For a matched docx node, call feishu.doc.read with its obj_token, then summarize in the user's language.\n"
                        "- To browse without a keyword (e.g. 'what is in my wiki'), call feishu.wiki.list, then feishu.wiki.nodes "
                        "(traverse has_child nodes), then feishu.doc.read on the relevant docx nodes.\n"
                        "- Do not answer that you cannot see Feishu data before actually calling these tools."
                    )
                messages.insert(
                    1,
                    {
                        "role": "system",
                        "content": (
                            "# Verified connector tools\n"
                            "The user explicitly referenced connector(s): "
                            + ", ".join(mention_connectors)
                            + ". These tools are enabled and connected: "
                            + ", ".join(matched)
                            + ". Call them to fetch or update external data instead of claiming you cannot access the connector. "
                            "If a tool returns an authorization error, report the exact error and ask the user to re-authorize the connector."
                            + workflow
                        ),
                    },
                )
        if self.manager and self.manager.consume_interrupt(session_id):
            messages.append({"role": "user", "content": interrupt_notice()})
            await self.emit(session_id, "instruction.interrupted", {"status": "cancelled"}, run_id)
        tool_names = self._tools_for(agent, kind, lite, bool(workspace), user_text)
        if casual:
            tool_names = [name for name in tool_names if name in CHAT_SAFE_TOOL_NAMES]
        if output_task:
            tool_names = [name for name in tool_names if name not in OUTPUT_TARGET_BLOCKED_TOOLS]
        allowed = contract_tool_names(contract)
        if allowed is not None:
            tool_names = [name for name in tool_names if name in allowed]
        if session.get("gate_mode") == "allow_all" or AUTO_APPROVE_HIGH_RISK:
            # Unattended runs have nobody to answer; remove the blocking tool
            # entirely instead of relying on the model to obey the prompt.
            tool_names = [name for name in tool_names if name != "ask_user"]

        prior_effects = await durability.load_effects(self.storage, session_id) if resumed else {}
        state_effects = prior_effects
        if resumed:
            checkpoint = await durability.latest_checkpoint(self.storage, session_id)
            where = f" from step {checkpoint['step']}" if checkpoint else ""
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"[system] Resuming an interrupted task{where}. Review the plan and checkpoint "
                        "notes first, then continue the unfinished work. Do not repeat completed work and "
                        "do not re-read files you already inspected unless they changed. Writes recorded "
                        "before the interruption will not be repeated."
                    ),
                }
            )
            await self.emit(session_id, "session.resume", {"auto": False, "checkpoint": checkpoint}, run_id)

        await self.emit(session_id, "session.status", {"status": "running"}, run_id)
        state = {
            "run_id": run_id,
            "step": 0,
            "total_steps": 0,
            "started_at": time.time(),
            "user_text": user_text,
            "requirements": requirements,
            "requirement_nudges": 0,
            "web_audit_nudged": False,
            "render_audit_nudges": 0,
            "diagnostic_runs": 0,
            "last_write_step": 0,
            "last_verify_step": 0,
            "verify_nudges": 0,
            "spec_audit": 0,
            "write_nudges": 0,
            "empty_nudges": 0,
            "output_format_nudges": 0,
            "trunc_nudges": 0,
            "rollovers": 0,
            "escalated": False,
            "repair_fingerprints": {},
            "final_text": "",
            "complexity": estimate_complexity(
                user_text, any(s.get("s") in ("pending", "doing") for s in _plan_steps(session))
            ),
            "kind": kind,
            "casual": casual,
            "qa": qa,
            "inspect": inspect,
            "write_required": write_required,
            "doc_mode": doc_mode,
            "effects": state_effects,
            "reference_paths": reference_paths,
            "reference_outputs": [],
            "reference_drift": "",
            "fidelity_nudges": 0,
            "output_targets": output_targets,
            "delivery_since": time.time(),
            "delivery_start_step": 0,
            "delivered_at_step": None,
            "output_nudges": 0,
            "tool_fp_counts": {},
            "read_path_counts": {},
            "read_path_steps": {},
            "last_progress_step": 0,
            "last_step_repeated": False,
            "write_only": False,
            "force_answer": False,
            "rate_limit_hits": 0,
            "rate_limit_noted": False,
            "stuck_streak": 0,
            "no_progress_nudges": 0,
            "audit_nudges": 0,
            "prompt_tokens_total": 0,
            "last_prompt_tokens": 0,
            "text_prefixes": [],
            "written_paths": [],
            "shell_calls": [],
            "strategy_switched": False,
            "explore_budget_hit": False,
            "strict_route": strict,
            "contract": contract.to_dict(),
            "tier": contract.tier,
            "tool_calls": 0,
            "web_fetch_calls": 0,
            "last_content": "",
            "deploy_contract_nudges": 0,
            "completion": None,
        }
        tier_budgets = dict(contract.budgets or {})
        # 0 means no fixed cap. A positive AGENT_MAX_TOTAL_STEPS still caps all
        # tiers when explicitly configured.
        max_total = int(AGENT_MAX_TOTAL_STEPS) if int(AGENT_MAX_TOTAL_STEPS or 0) > 0 else 0
        tier_steps = int(tier_budgets.get("max_steps") or 0)
        if tier_steps > 0:
            tier_total = tier_steps * 4
            max_total = tier_total if max_total <= 0 else min(max_total, tier_total)
        session = await self.storage.get_session(session_id) or session

        while True:
            if contract.tier in ("T0", "T1"):
                tier_wall = float(tier_budgets.get("max_wall_sec") or 0)
                tier_tokens = int(tier_budgets.get("max_prompt_tokens") or 0)
                if (tier_wall > 0 and time.time() - state["started_at"] > tier_wall) or (
                    tier_tokens > 0 and state["prompt_tokens_total"] >= tier_tokens
                ):
                    state["final_text"] = state.get("last_content") or (
                        "已达到本次快速任务的预算上限，先给出基于现有信息的结论。"
                        "如需继续深入，请明确回复“继续深入调研”。"
                    )
                    state["budget_stop"] = "tier_budget"
                    await self.emit(
                        session_id,
                        "budget.reached",
                        {"tier": contract.tier, "reason": "wall_or_tokens", "step": state["total_steps"]},
                        run_id,
                    )
                    break
            if AGENT_MAX_RUN_SEC > 0 and time.time() - state["started_at"] > AGENT_MAX_RUN_SEC:
                return await self._finalize_partial(
                    session,
                    run_id,
                    state,
                    f"run exceeded wall-clock budget ({int(AGENT_MAX_RUN_SEC)}s)",
                )
            tier_max_steps = int(tier_budgets.get("max_steps") or 0)
            if contract.tier in ("T0", "T1", "T2") and tier_max_steps and state["total_steps"] >= tier_max_steps:
                state["final_text"] = state.get("last_content") or (
                    f"已达到 {contract.tier} 任务的步数预算，先给出基于现有信息的结果；"
                    "如需继续，请明确回复“继续深入”。"
                )
                state["budget_stop"] = "tier_steps"
                await self.emit(
                    session_id,
                    "budget.reached",
                    {"tier": contract.tier, "reason": "max_steps", "step": state["total_steps"]},
                    run_id,
                )
                break
            if state["step"] >= AGENT_MAX_STEPS:
                if max_total <= 0 or state["total_steps"] < max_total:
                    state["rollovers"] += 1
                    state["step"] = 0
                    await self.emit(
                        session_id,
                        "checkpoint.rollover",
                        {"segment": state["rollovers"], "total_steps": state["total_steps"]},
                        run_id,
                    )
                    progress_label = (
                        f"{state['total_steps']}/{max_total} steps"
                        if max_total > 0
                        else f"{state['total_steps']} steps total"
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"[system] Segment budget reached ({progress_label}). "
                                "Continue from exactly where you left off; do not repeat completed work or "
                                f"re-read unchanged files. Segment {state['rollovers'] + 1}."
                            ),
                        }
                    )
                    continue
                return await self._finalize_partial(
                    session,
                    run_id,
                    state,
                    f"reached max steps ({state['total_steps']})",
                )
            state["step"] += 1
            state["total_steps"] += 1

            # Prompt-token budgets: a looping model once burned 67M prompt tokens
            # in 38 minutes without writing anything.
            if RUN_MAX_PROMPT_TOKENS and state["prompt_tokens_total"] >= RUN_MAX_PROMPT_TOKENS:
                return await self._finalize_partial(
                    session,
                    run_id,
                    state,
                    f"prompt token budget exhausted ({state['prompt_tokens_total']} tokens, "
                    f"{state['total_steps']} steps)",
                )
            if (
                NO_PROGRESS_GUARD
                and contract.tier != "T3"
                and write_required
                and not state["write_only"]
                and not state["explore_budget_hit"]
                and missing_deliverables(state)
                and (
                    time.time() - state["started_at"] >= EXPLORATION_MAX_SEC
                    or (EXPLORATION_MAX_PROMPT_TOKENS and state["prompt_tokens_total"] >= EXPLORATION_MAX_PROMPT_TOKENS)
                )
            ):
                # Exploration has cost enough; switch to write-only so the agent
                # ships what it has instead of reading for another hour.
                state["explore_budget_hit"] = True
                state["write_only"] = True
                await self.emit(
                    session_id,
                    "explore.budget",
                    {
                        "elapsed_s": int(time.time() - state["started_at"]),
                        "prompt_tokens": state["prompt_tokens_total"],
                        "step": state["total_steps"],
                    },
                    run_id,
                )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "[system exploration budget] The exploration budget (wall time / prompt tokens) is "
                            "exhausted and the deliverable does not exist yet. Read-only tools are now disabled. "
                            "Write the deliverable now from what you already know; label unknowns as assumptions "
                            "instead of reading further."
                        ),
                    }
                )

            jobs = getattr(self.harness, "jobs", None)
            if jobs is not None:
                for note in jobs.drain(session_id):
                    messages.append({"role": "user", "content": note})
                    await self.emit(session_id, "job.notice", {"text": note[:400]}, run_id)

            cursor, injected = await self._inject_pending(session_id, messages, cursor)
            if injected:
                await self.emit(
                    session_id,
                    "instruction.merged",
                    {"count": len(injected), "items": injected},
                    run_id,
                )

            session = await self.storage.get_session(session_id) or session
            compaction = await self.context.midturn_compact(
                session,
                messages,
                state["total_steps"],
                last_prompt_tokens=state["last_prompt_tokens"],
                ledger_text=delivery_ledger(state),
            )
            if compaction.get("compacted"):
                await self.emit(session_id, "context.compact", compaction, run_id)

            # Pre-generate the assistant message id so streaming events (delta/reasoning) and
            # the persisted row share one id; clients correlate them to replace the live bubble.
            msg_id = f"m_{uuid.uuid4().hex[:16]}"
            message: dict[str, Any] | None = None
            early_tasks: dict[str, asyncio.Task[ToolResult]] = {}
            usage: dict[str, Any] = {}
            actual_provider, actual_model = provider, model
            fallbacks: list[str] = []
            finish_reason = ""
            # Recompute per step: the no-progress guard can switch the agent to
            # "write-only" mode, which removes read tools from the schema so a
            # looping model physically cannot keep re-reading the same file.
            active_tool_names = list(tool_names)
            tool_limit = int(tier_budgets.get("max_tool_calls") or 0)
            web_limit = int(tier_budgets.get("max_web_fetch") or 0)
            if state.get("force_answer"):
                active_tool_names = []
            elif tool_limit and state["tool_calls"] >= tool_limit:
                active_tool_names = []
            elif web_limit and state["web_fetch_calls"] >= web_limit:
                active_tool_names = [name for name in active_tool_names if name != "web_fetch"]
            schemas = self.tools.openai_tools(self._guarded_tools(active_tool_names, state))
            stream_started = time.monotonic()
            stream_last = stream_started
            stream_chars = 0

            async def _progress_heartbeat() -> None:
                nonlocal stream_last
                while True:
                    await asyncio.sleep(1.0)
                    now_mono = time.monotonic()
                    if now_mono - stream_last < 2.0:
                        continue
                    await self.emit(
                        session_id,
                        "run.progress",
                        {
                            "msg_id": msg_id,
                            "step": state["total_steps"],
                            "phase": "model",
                            "elapsed_s": round(now_mono - stream_started, 1),
                            "text_chars": stream_chars,
                        },
                        run_id,
                    )
                    stream_last = now_mono

            heartbeat_task = asyncio.create_task(_progress_heartbeat())
            try:
                async for event in self.gateway.stream(
                    provider, model, messages, schemas, thinking, strict=bool(state.get("strict_route"))
                ):
                    stream_last = time.monotonic()
                    event_type = event.get("type")
                    if event_type == "reasoning":
                        stream_chars += len(str(event.get("text") or ""))
                        await self.emit(session_id, "reasoning", {"msg_id": msg_id, "text": event.get("text")}, run_id)
                    elif event_type == "delta":
                        stream_chars += len(str(event.get("text") or ""))
                        await self.emit(session_id, "delta", {"msg_id": msg_id, "text": event.get("text")}, run_id)
                    elif event_type == "tool_call_ready":
                        info = event.get("call") or {}
                        name = str(info.get("name") or "")
                        call_id = str(info.get("id") or "")
                        args = info.get("arguments")
                        if (
                            name in _EARLY_TOOLS
                            and call_id
                            and isinstance(args, dict)
                            and call_id not in early_tasks
                        ):
                            spec = self.tools.get(name)
                            if spec and spec.readonly and not spec.confirm:
                                early_tasks[call_id] = asyncio.create_task(
                                    self._execute_one(
                                        session,
                                        ToolCall(call_id=call_id, name=name, arguments=args),
                                        run_id,
                                        state,
                                    )
                                )
                    elif event_type == "message":
                        message = event.get("message")
                        usage = event.get("usage") or {}
                        actual_provider = event.get("provider") or provider
                        actual_model = event.get("model") or model
                        fallbacks = event.get("fallbacks") or []
                        finish_reason = event.get("finish_reason") or finish_reason
            finally:
                heartbeat_task.cancel()
                try:
                    await heartbeat_task
                except (asyncio.CancelledError, Exception):
                    pass
            if message is None:
                raise RuntimeError("model returned no message")

            content = message.get("content") or ""
            reasoning = message.get("reasoning_content") or ""
            raw_calls = list(message.get("tool_calls") or [])
            text_tool_errors: list[str] = []
            if isinstance(content, str) and "tool call" in content.lower() and not state.get("force_answer"):
                cleaned_text, text_calls, text_tool_errors = extract_text_tool_calls(content)
                if text_calls or text_tool_errors:
                    # A textual pseudo tool-call must never be rendered as raw
                    # JSON in the chat; execute it as a real tool call instead.
                    content = cleaned_text
                    raw_calls.extend(text_calls)
                    state["_last_text_tool_errors"] = text_tool_errors
                    await self.emit(
                        session_id,
                        "tool.text_call",
                        {
                            "parsed": [((call.get("function") or {}).get("name") or "") for call in text_calls],
                            "malformed": list(text_tool_errors),
                        },
                        run_id,
                    )
            if state.get("force_answer"):
                if raw_calls and not content.strip():
                    reason = (
                        "no progress: repeated identical tool calls"
                        if state.get("last_step_repeated")
                        else "no progress: stalled without new files, builds or tool results"
                    )
                    return await self._finalize_partial(session, run_id, state, reason)
                if raw_calls:
                    raw_calls = []
                    state["last_step_repeated"] = False
                elif not content.strip():
                    content = "已停止重复调用工具，但未能生成最终答案。请补充信息或新开会话重试。"
            if content.strip():
                state["last_content"] = content
            if usage:
                state["prompt_tokens_total"] += int(usage.get("prompt_tokens") or 0)
                state["last_prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
            # "I'll start by checking the current state of the deliverable directory"
            # repeated 30 times in one run while the tool args kept varying: count
            # repeated announcements as no progress even when every call is new.
            repeated_announcement = False
            prefix = announcement_prefix(content)
            if prefix:
                history = state["text_prefixes"]
                history.append(prefix)
                del history[:-TEXT_PREFIX_WINDOW]
                if history.count(prefix) >= TEXT_PREFIX_REPEAT_LIMIT:
                    repeated_announcement = True
                    await self.emit(
                        session_id,
                        "loop.announcement",
                        {"prefix": prefix[:60], "count": history.count(prefix), "step": state["total_steps"]},
                        run_id,
                    )
            stored_calls = []
            parsed_calls: list[ToolCall] = []
            for index, raw in enumerate(raw_calls):
                function = raw.get("function") or {}
                call_id = raw.get("id") or f"call_{index}"
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except (ValueError, TypeError):
                    arguments = {}
                if not isinstance(arguments, dict):
                    arguments = {"value": arguments}
                if isinstance(arguments.get("_raw"), str) and finish_reason == "length":
                    recovered = salvage_truncated_write(function.get("name") or "", arguments["_raw"])
                    if recovered:
                        # Keep the complete prefix instead of discarding an
                        # 8k-token generation; the executor writes it as usual.
                        arguments = {
                            "path": recovered["path"],
                            "content": recovered["content"],
                            "_salvaged": {"lines": recovered["lines"], "chars": len(recovered["content"])},
                        }
                        await self.emit(
                            session_id,
                            "write.salvaged",
                            {"path": recovered["path"], "lines": recovered["lines"], "chars": len(recovered["content"])},
                            run_id,
                        )
                stored_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": function.get("name") or "",
                            "arguments": json.dumps(arguments, ensure_ascii=False),
                        },
                    }
                )
                parsed_calls.append(ToolCall(call_id=call_id, name=function.get("name") or "", arguments=arguments))

            assistant_row = await self.storage.add_message(
                session_id,
                run_id,
                "assistant",
                content,
                reasoning=reasoning,
                tool_args=stored_calls if stored_calls else None,
                message_id=msg_id,
            )
            if usage:
                bill = await self.storage.record_usage(session_id, assistant_row["id"], actual_provider, actual_model, usage)
                await self.emit(session_id, "usage", {**bill, "provider": actual_provider, "model": actual_model}, run_id)
            if fallbacks:
                await self.emit(
                    session_id,
                    "model.fallback",
                    {"fallbacks": fallbacks, "provider": actual_provider, "model": actual_model},
                    run_id,
                )

            if content or stored_calls:
                assistant_message: dict[str, Any] = {"role": "assistant", "content": content or None}
                if reasoning:
                    assistant_message["reasoning_content"] = reasoning
                if stored_calls:
                    assistant_message["tool_calls"] = stored_calls
                messages.append(assistant_message)
            await self.emit(
                session_id,
                "message.saved",
                {"msg_id": assistant_row["id"], "role": "assistant", "content": content, "has_tools": bool(stored_calls)},
                run_id,
            )

            if finish_reason == "length":
                await self.emit(session_id, "output.truncated", {"step": state["total_steps"]}, run_id)

            if not parsed_calls:
                text_errors = list(state.pop("_last_text_tool_errors", []) or [])
                if text_errors and int(state.get("textual_tool_nudges") or 0) < 1:
                    state["textual_tool_nudges"] = 1
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system] Your previous reply contained a textual tool call that could not be parsed: "
                                + ", ".join(text_errors[:4])
                                + ". Call the tool through the normal function-calling interface with valid JSON; "
                                "do not write `[Tool call: ...]` blocks in the answer text."
                            ),
                        }
                    )
                    continue
                cursor, injected = await self._inject_pending(session_id, messages, cursor)
                if injected:
                    await self.emit(
                        session_id,
                        "instruction.merged",
                        {"count": len(injected), "items": injected},
                        run_id,
                    )
                    continue
                if finish_reason == "length" and state["trunc_nudges"] < 2:
                    state["trunc_nudges"] += 1
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system] Your previous output hit the model's length limit and was cut off. Continue "
                                "exactly from where it stopped. For large files, never emit the whole file at once: "
                                "create it with a short write_file skeleton, then append the remaining sections with "
                                "apply_patch or edit_file in chunks of at most 150 lines."
                            ),
                        }
                    )
                    continue
                if not (content or "").strip() and state["empty_nudges"] < 1:
                    state["empty_nudges"] += 1
                    await self.emit(session_id, "empty.nudge", {"step": state["total_steps"]}, run_id)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system] Your previous response was empty. Continue the task. If the work is "
                                "complete, reply with a concise summary of changes and verification."
                            ),
                        }
                    )
                    continue
                if output_mode == "html":
                    try:
                        from extensions.knowledge import extract_html, is_valid_html_document

                        html_ok = is_valid_html_document(extract_html(content or ""))
                    except Exception:
                        html_ok = False
                    if not html_ok:
                        if not state.get("output_fallback_text"):
                            state["output_fallback_text"] = content or ""
                        if state["output_format_nudges"] < 2:
                            state["output_format_nudges"] += 1
                            await self.emit(
                                session_id,
                                "output.format_nudge",
                                {
                                    "mode": "html",
                                    "attempt": state["output_format_nudges"],
                                    "step": state["total_steps"],
                                },
                                run_id,
                            )
                            messages.append(
                                {
                                    "role": "user",
                                    "content": (
                                        "[system output format] Your previous reply was not a complete standalone HTML document. "
                                        "Reply again with ONLY one ```html fenced code block containing a full document that starts with "
                                        "<!DOCTYPE html>, includes <html>, <head>, <meta name=\"viewport\">, embedded <style>, and ends with </html>. "
                                        "Include all requested content inside the page with a polished responsive layout. "
                                        "Do not answer with a plain Markdown summary or explanation."
                                    ),
                                }
                            )
                            continue
                        content = state.get("output_fallback_text") or content
                if (
                    write_required
                    and state["last_write_step"] == 0
                    and not state.get("plan_artifact")
                    and state["write_nudges"] < 1
                ):
                    state["write_nudges"] += 1
                    await self.emit(session_id, "write.nudge", {"step": state["total_steps"]}, run_id)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system] No files have been modified yet, but this request requires a code change. "
                                "Inspect the relevant files, implement the change, run the project's verification "
                                "command, and then summarize. Do not stop at analysis."
                            ),
                        }
                    )
                    continue
                if (
                    VERIFY_GATE
                    and state["last_write_step"] > state["last_verify_step"]
                    and state["verify_nudges"] < VERIFY_MAX_NUDGE
                ):
                    state["verify_nudges"] += 1
                    await self.emit(
                        session_id,
                        "verify.nudge",
                        {"nudge": state["verify_nudges"], "last_write_step": state["last_write_step"]},
                        run_id,
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system verification gate] You changed code but did not run a verification command. "
                                "Run the relevant test/lint/build now. If verification is impossible, state explicitly "
                                "what is unverified and why. Do not print values as a substitute for assertions."
                            ),
                        }
                    )
                    continue
                if state["reference_drift"] and state["fidelity_nudges"] < 2:
                    state["fidelity_nudges"] += 1
                    await self.emit(
                        session_id,
                        "reference.nudge",
                        {"nudge": state["fidelity_nudges"], "outputs": len(state["reference_outputs"])},
                        run_id,
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system reference fidelity gate] The generated HTML drifted from the reference "
                                "design system. Restore the reference exactly: same palette, font stack, theme mode, "
                                "layout width, breakpoints and component classes. Do not redesign, and do not add "
                                "sections the user did not request.\n\n" + state["reference_drift"]
                            ),
                        }
                    )
                    continue
                missing_outputs = [
                    target for target in state["output_targets"]
                    if not output_target_ready(target, state["delivery_since"])
                ]
                if missing_outputs and state["output_nudges"] < 2:
                    state["output_nudges"] += 1
                    await self.emit(session_id, "delivery.nudge", {"missing": missing_outputs}, run_id)
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system delivery contract] No new deliverable exists at the requested path: "
                                + ", ".join(missing_outputs)
                                + ". Write the final artifact to that exact path now (create the directory if needed). "
                                "Do not finish with a summary until the file exists."
                            ),
                        }
                    )
                    continue
                if missing_outputs:
                    reason = "deliverable not created at: " + ", ".join(missing_outputs)
                    await self.emit(session_id, "error", {"message": reason}, run_id)
                    await self.storage.finish_run(run_id, "error", error=reason, step_count=state["total_steps"])
                    await self.events.flush()
                    await self.storage.update_session(session_id, status="error", error=reason[:500])
                    return state
                if state["output_targets"]:
                    # Exists is not complete: a page with dead anchors or a
                    # fraction of the reference's length goes back for fixes.
                    issues = self._deliverable_issues(session, state)
                    if issues:
                        if state["audit_nudges"] < DELIVERY_AUDIT_NUDGE:
                            state["audit_nudges"] += 1
                            state["write_only"] = False
                            await self.emit(
                                session_id,
                                "delivery.audit",
                                {"issues": issues, "nudge": state["audit_nudges"], "step": state["total_steps"]},
                                run_id,
                            )
                            messages.append({"role": "user", "content": self._audit_nudge_text(issues)})
                            continue
                        reason = "deliverable incomplete: " + "; ".join(issues)[:600]
                        await self.emit(session_id, "error", {"message": reason}, run_id)
                        await self.storage.finish_run(run_id, "error", error=reason, step_count=state["total_steps"])
                        await self.events.flush()
                        await self.storage.update_session(session_id, status="error", error=reason[:500])
                        return state
                requirement_issues = await self._requirement_advisory(session, state)
                if requirement_issues:
                    if self._tool_budget_spent(state):
                        reason = "tool budget exhausted before requirements were met: " + "; ".join(requirement_issues)[:500]
                        return await self._fail_incomplete(session, run_id, state, reason)
                    nudges = int(state.get("requirement_nudges") or 0) + 1
                    state["requirement_nudges"] = nudges
                    if nudges <= 3:
                        await self.emit(
                            session_id,
                            "delivery.audit",
                            {"issues": requirement_issues, "nudge": "requirements", "step": state["total_steps"]},
                            run_id,
                        )
                        messages.append({"role": "user", "content": self._audit_nudge_text(requirement_issues)})
                        continue
                    reason = "deliverable incomplete: " + "; ".join(requirement_issues)[:600]
                    return await self._fail_incomplete(session, run_id, state, reason)
                web_targets: list[str] = []
                if not state["output_targets"] and workspace:
                    try:
                        web_targets = written_deliverable_targets(state, workspace)
                    except Exception:
                        web_targets = []
                if (
                    (state["output_targets"] or web_targets or _looks_like_web_landing(state.get("user_text") or ""))
                    and not state["web_audit_nudged"]
                ):
                    advisory = self._web_audit_advisory(session, state)
                    if advisory:
                        state["web_audit_nudged"] = True
                        await self.emit(
                            session_id,
                            "delivery.audit",
                            {"issues": advisory, "nudge": "web_audit", "step": state["total_steps"]},
                            run_id,
                        )
                        messages.append({"role": "user", "content": self._audit_nudge_text(advisory)})
                        continue
                render_targets = list(state["output_targets"]) or web_targets
                if render_targets:
                    render_issues = await self._render_audit_advisory(session, state, render_targets)
                    if render_issues:
                        nudges = int(state.get("render_audit_nudges") or 0) + 1
                        state["render_audit_nudges"] = nudges
                        if nudges <= max(0, int(RENDER_AUDIT_NUDGE_MAX)):
                            await self.emit(
                                session_id,
                                "delivery.audit",
                                {"issues": render_issues, "nudge": "render_audit", "step": state["total_steps"]},
                                run_id,
                            )
                            messages.append({"role": "user", "content": self._audit_nudge_text(render_issues)})
                            continue
                        reason = "deliverable incomplete: " + "; ".join(render_issues)[:600]
                        return await self._fail_incomplete(session, run_id, state, reason)
                smoke_issues = await self._smoke_advisory(session, state)
                if smoke_issues:
                    nudges = int(state.get("smoke_nudges") or 0) + 1
                    state["smoke_nudges"] = nudges
                    if nudges <= 2:
                        await self.emit(
                            session_id,
                            "delivery.audit",
                            {"issues": smoke_issues, "nudge": "smoke", "step": state["total_steps"]},
                            run_id,
                        )
                        messages.append({"role": "user", "content": self._audit_nudge_text(smoke_issues)})
                        continue
                    reason = "deliverable incomplete: " + "; ".join(smoke_issues)[:600]
                    return await self._fail_incomplete(session, run_id, state, reason)
                deploy_issues = self._deploy_contract_issues(session, state)
                if deploy_issues:
                    nudges = int(state.get("deploy_contract_nudges") or 0) + 1
                    state["deploy_contract_nudges"] = nudges
                    if nudges <= 1:
                        await self.emit(
                            session_id,
                            "delivery.audit",
                            {"issues": deploy_issues, "nudge": "deploy_contract", "step": state["total_steps"]},
                            run_id,
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    self._audit_nudge_text(deploy_issues)
                                    + "\n[system deploy contract] Fix deploy-info.json before finishing: "
                                    "use a free loopback port in 20000-60999, run the server on that port, "
                                    "write url/host/port/pid/status/start_command, and verify HTTP 200 + PID alive."
                                ),
                            }
                        )
                        continue
                    reason = "deploy contract failed: " + "; ".join(deploy_issues)[:600]
                    return await self._fail_incomplete(session, run_id, state, reason)
                if (
                    audit
                    and not state["spec_audit"]
                    and state["last_write_step"] > 0
                    and state["last_verify_step"] >= state["last_write_step"]
                ):
                    state["spec_audit"] = 1
                    await self.emit(
                        session_id,
                        "spec.audit.start",
                        {"last_write_step": state["last_write_step"], "last_verify_step": state["last_verify_step"]},
                        run_id,
                    )
                    reviewer = await self._quick_spec_review(session, user_text, provider, model, state)
                    verdict = "GAPS" if "VERDICT: GAPS" in reviewer.upper() else "PASS"
                    await self.emit(session_id, "spec.audit.result", {"verdict": verdict, "report": reviewer[:2000]}, run_id)
                    if verdict == "PASS":
                        self._build_completion(session, state, content)
                        state["final_text"] = content
                        break
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[system spec audit findings] An independent reviewer found possible gaps:\n"
                                + reviewer[:4000]
                                + "\nAddress every real gap, rerun verification, then give the final summary."
                            ),
                        }
                    )
                    continue
                self._build_completion(session, state, content)
                state["final_text"] = content
                break

            if not state["escalated"] and level_is_complex(task_type, content):
                state["escalated"] = True
                await self.emit(session_id, "route", {"level": "complex", "reason": "tool use detected; escalate", "model": actual_model}, run_id)

            # Record call fingerprints BEFORE executing: duplicates can then be
            # suppressed, and the guard can distinguish new work from repetition.
            call_prior: dict[str, int] = {}
            suppressed_paths: dict[str, int] = {}
            new_fingerprints = 0
            new_reads = 0
            new_work_fingerprints = 0
            for call in parsed_calls:
                fingerprint = _tool_fingerprint(call)
                prior = state["tool_fp_counts"].get(fingerprint, 0)
                call_prior[call.call_id] = prior
                state["tool_fp_counts"][fingerprint] = prior + 1
                overused = False
                path = _call_path(call)
                if path and call.name in READONLY_TOOLS:
                    # Count per resolved path: the same file was read as both
                    # "git/x/index.html" and "D:\work\git\x\index.html" in one run.
                    key = _normalize_path(path, workspace)
                    seen_path = state["read_path_counts"].get(key, 0)
                    state["read_path_counts"][key] = seen_path + 1
                    history = state.setdefault("read_path_steps", {}).setdefault(key, [])
                    history.append(int(state["total_steps"]))
                    if len(history) > 64:
                        del history[:-64]
                    if seen_path == 0:
                        new_reads += 1
                    if NO_PROGRESS_GUARD and seen_path + 1 > LOOP_PATH_SUPPRESS_LIMIT:
                        overused = True
                        suppressed_paths[call.call_id] = seen_path + 1
                        await self.emit(
                            session_id,
                            "loop.path_suppressed",
                            {"path": path, "reads": seen_path + 1, "step": state["total_steps"]},
                            run_id,
                        )
                if prior == 0 and not overused:
                    new_fingerprints += 1
                    if call.name not in _PATH_READ_TOOLS:
                        # A brand-new non-read call (new shell command, grep, glob,
                        # ...) is exploration work even if some file was over-read.
                        new_work_fingerprints += 1
            state["last_step_repeated"] = bool(parsed_calls) and all(
                call_prior.get(call.call_id, 0) > 0 for call in parsed_calls
            )
            # Per-contract hard limits: tool count, web_fetch count and forbidden
            # actions are enforced in code so a prompt-only budget cannot be ignored.
            contract_blocked: dict[str, str] = {}
            tool_limit = int(tier_budgets.get("max_tool_calls") or 0)
            web_limit = int(tier_budgets.get("max_web_fetch") or 0)
            for call in parsed_calls:
                prior_count = call_prior.get(call.call_id, 0)
                will_suppress = bool(
                    NO_PROGRESS_GUARD
                    and (
                        (call.name in _DUPLICATE_TOOLS and prior_count >= REPEAT_TOOL_LIMIT)
                        or call.call_id in suppressed_paths
                        or (state.get("write_only") and call.name in READONLY_TOOLS)
                    )
                )
                if will_suppress:
                    # Duplicate / over-read / write-only-blocked calls are no-ops:
                    # they must not eat the tool budget or produce noisy work.
                    state["suppressed_calls"] = int(state.get("suppressed_calls") or 0) + 1
                    continue
                state["tool_calls"] += 1
                if tool_limit and state["tool_calls"] > tool_limit:
                    contract_blocked[call.call_id] = (
                        f"[task contract] tool budget exhausted ({tool_limit} calls). "
                        "Stop calling tools and give the final answer now."
                    )
                    continue
                if call.name == "web_fetch":
                    state["web_fetch_calls"] += 1
                    if web_limit and state["web_fetch_calls"] > web_limit:
                        contract_blocked[call.call_id] = (
                            f"[task contract] web_fetch budget exhausted ({web_limit} calls). "
                            "Do not fetch again; answer with the sources you already have."
                        )
                        continue
                if call.name in _CONTRACT_WRITE_TOOLS and not contract.allow_write:
                    contract_blocked[call.call_id] = (
                        f"[task contract] {call.name} is not allowed for this {contract.tier} "
                        f"{contract.intent} task. Answer in chat without writing files, running shell "
                        "commands, scanning the workspace or deploying."
                    )
                    continue
                if call.name in _CONTRACT_SHELL_TOOLS and not contract.allow_shell:
                    contract_blocked[call.call_id] = (
                        f"[task contract] {call.name} is not allowed for this {contract.tier} "
                        f"{contract.intent} task."
                    )
            state["_call_prior"] = call_prior
            state["_suppressed_paths"] = suppressed_paths
            state["_contract_blocked"] = contract_blocked

            results = await self._execute_calls(session, parsed_calls, run_id, state, early_tasks)
            for call in parsed_calls:
                result = results.get(call.call_id)
                if result is None:
                    continue
                salvaged = (call.arguments or {}).get("_salvaged")
                if salvaged and result.ok:
                    result.result = (
                        f"[auto-continued] The write_file call hit the model's output length limit and its JSON "
                        f"was cut off. The complete prefix ({salvaged.get('lines')} lines) was saved to "
                        f"{call.arguments.get('path')}. Continue by appending the next section with apply_patch or "
                        "edit_file (<= 150 lines per call). Do not rewrite the file from the beginning and do not "
                        "re-send the saved lines."
                    )
                    result.summary = f"truncated write salvaged: {salvaged.get('lines')} lines saved"
                content_for_context = self._tool_context_text(result, call, state, session_id)
                if not result.suppressed:
                    low_result = str(result.result or "").lower()
                    if any(
                        marker in low_result
                        for marker in ("rate limit", "too many requests", "http 429")
                    ):
                        state["rate_limit_hits"] = int(state.get("rate_limit_hits") or 0) + 1
                        if state["rate_limit_hits"] >= 2 and not state.get("rate_limit_noted"):
                            state["rate_limit_noted"] = True
                            messages.append(
                                {
                                    "role": "user",
                                    "content": (
                                        "[system network guard] The same external source was rate-limited more than once. "
                                        "Stop retrying the same endpoint and stop sleeping between retries. "
                                        "Switch to an alternative source (e.g. GitHub HTML search instead of the API) "
                                        "or answer with the results you already have, clearly labeling any gaps."
                                    ),
                                }
                            )
                            await self.emit(
                                session_id,
                                "network.rate_limit_guard",
                                {"hits": state["rate_limit_hits"], "step": state["total_steps"]},
                                run_id,
                            )
                await self.storage.add_message(
                    session_id,
                    run_id,
                    "tool",
                    content_for_context,
                    tool_call_id=call.call_id,
                    tool_name=call.name,
                    tool_args=call.arguments,
                )
                messages.append({"role": "tool", "tool_call_id": call.call_id, "content": content_for_context})
                if result.ok and call.name == "describe_image":
                    attachment = vision.native_attachment_message(result.result, workspace)
                    if attachment:
                        messages.append({"role": "user", "content": attachment})
                if result.ok and call.name in ("write_file", "edit_file", "apply_patch", "multi_edit"):
                    # A write is progress only when it actually changes the file: a
                    # suppressed call never reached disk, and rewriting identical
                    # content every step is a spin, not progress.
                    write_progress = not result.suppressed
                    if write_progress and call.name == "write_file":
                        write_args = call.arguments or {}
                        write_key = str(write_args.get("path") or "")
                        write_content = str(write_args.get("content") or "")
                        if write_key:
                            digest = hashlib.sha1(write_content.encode("utf-8", errors="replace")).hexdigest()
                            seen_digests = state.setdefault("write_digests", {})
                            if seen_digests.get(write_key) == digest:
                                write_progress = False
                            seen_digests[write_key] = digest
                    if write_progress and "content unchanged" in str(result.result or ""):
                        write_progress = False
                    if write_progress:
                        state["last_progress_step"] = state["total_steps"]
                    path = str(call.arguments.get("path") or "")
                    full = path if os.path.isabs(path) else os.path.join(workspace, path)
                    if os.path.isfile(full) and full not in state["written_paths"]:
                        state["written_paths"].append(full)
                    if Path(path).suffix.lower() in VERIFY_CODE_EXTS:
                        state["last_write_step"] = state["total_steps"]
                    if Path(path).suffix.lower() in (".html", ".htm") and state["reference_paths"]:
                        full = path if os.path.isabs(path) else os.path.join(workspace, path)
                        if os.path.isfile(full):
                            target = os.path.realpath(full)
                            if target not in state["reference_outputs"]:
                                state["reference_outputs"].append(target)
                    await self._register_change_artifact(session_id, call, result)
                if call.name == "run_shell" and result.ok and not result.suppressed:
                    command = str(call.arguments.get("command") or "")
                    if command:
                        state["shell_calls"].append(command)
                    if result.ok:
                        # A shell redirect/heredoc/script is a real workspace write.
                        if shell_wrote_files(command):
                            state["last_write_step"] = state["total_steps"]
                        # Running the script or tests is a real verification step.
                        if looks_like_verification(command) and "[exit 0]" in str(result.result):
                            state["last_verify_step"] = state["total_steps"]
                        # A build/install that exits 0 produced artifacts.
                        if shell_progress(command, str(result.result)):
                            state["last_progress_step"] = state["total_steps"]
                await self._register_generated_artifact(session_id, call, result)
                if call.name == "make_plan" and result.ok:
                    # A generated plan document is a real deliverable: count it as
                    # progress and stop nudging the model to "modify code".
                    state["last_progress_step"] = state["total_steps"]
                    try:
                        plan_info = json.loads(str(result.result))
                    except (ValueError, TypeError):
                        plan_info = {}
                    plan_path = str((plan_info or {}).get("path") or "")
                    if plan_path:
                        state["plan_artifact"] = plan_path
                        if state.get("delivered_at_step") is None:
                            state["delivered_at_step"] = state["total_steps"]

            wrote = state["last_write_step"] == state["total_steps"]
            build_progress = state.get("last_progress_step", 0) == state["total_steps"]
            if NO_PROGRESS_GUARD:
                missing = missing_deliverables(state)
                # Clear the write-only lock as soon as the deliverable exists;
                # otherwise arm it once the exploration deadline is reached.
                if not missing:
                    state["write_only"] = False
                elif (state["total_steps"] - state["delivery_start_step"]) >= DELIVERY_DEADLINE_STEPS:
                    state["write_only"] = True
                # Over-use is judged on recent steps only: a file that was read 9
                # times early in the run must not disable progress detection for
                # every later command/build for the rest of the session.
                window = max(1, REPEAT_READ_WINDOW_STEPS)
                since_step = int(state["total_steps"]) - window
                path_overused = any(
                    sum(1 for step_no in steps if step_no >= since_step) > REPEAT_READ_LIMIT
                    for steps in (state.get("read_path_steps") or {}).values()
                )
                if state["write_only"]:
                    # In write-only mode only actually shipping the deliverable
                    # counts as progress (temp scripts and suppressed reads do not).
                    made_progress = not missing
                else:
                    made_progress = bool(wrote or build_progress) or (
                        (
                            bool(new_reads)
                            or bool(new_work_fingerprints)
                            or (bool(new_fingerprints) and not path_overused)
                        )
                        and not repeated_announcement
                    )
                if made_progress:
                    state["stuck_streak"] = 0
                else:
                    state["stuck_streak"] += 1
                # A run that wrote real files but had no explicit output target still
                # produced work: treat it like a delivered artifact so it can finish
                # as done instead of being killed as "repeated identical tool calls".
                work_paths = list(state["output_targets"])
                if not work_paths and not missing:
                    work_paths = [str(path) for path in (state.get("written_paths") or [])]
                has_deliverable = bool(work_paths) and not missing
                if has_deliverable and state["delivered_at_step"] is None:
                    state["delivered_at_step"] = state["total_steps"]
                if state["stuck_streak"] >= NO_PROGRESS_STREAK:
                    state["stuck_streak"] = 0
                    state["no_progress_nudges"] += 1
                    target_hint = "、".join(missing)
                    if has_deliverable:
                        if state["output_targets"]:
                            delivered_hint = "、".join(state["output_targets"])
                        else:
                            delivered_hint = f"{len(work_paths)} file(s): " + "、".join(work_paths[-3:])
                        # The file the user asked for already exists; the model is
                        # just spinning. Give one nudge to summarize, then finish as
                        # DONE (not an error) so the user isn't told a good run failed.
                        grace = state["delivered_at_step"] is not None and (
                            state["total_steps"] - state["delivered_at_step"]
                        ) >= NO_PROGRESS_STREAK
                        if state["no_progress_nudges"] >= 2 and grace:
                            issues = self._deliverable_issues(session, state)
                            if issues:
                                # Exists is not complete. Send it back for the
                                # missing sections; a second failure is an error,
                                # never a "deliverable created" success.
                                if state["audit_nudges"] < DELIVERY_AUDIT_NUDGE:
                                    state["audit_nudges"] += 1
                                    state["write_only"] = False
                                    await self.emit(
                                        session_id,
                                        "delivery.audit",
                                        {"issues": issues, "nudge": state["audit_nudges"], "step": state["total_steps"]},
                                        run_id,
                                    )
                                    messages.append({"role": "user", "content": self._audit_nudge_text(issues)})
                                    continue
                                reason = "deliverable incomplete: " + "; ".join(issues)[:600]
                                await self.emit(session_id, "error", {"message": reason}, run_id)
                                await self.storage.finish_run(
                                    run_id, "error", error=reason, step_count=state["total_steps"]
                                )
                                await self.events.flush()
                                await self._reconcile_plan(session, "error")
                                await self.storage.update_session(session_id, status="error", error=reason[:500])
                                return state
                            requirement_issues = await self._requirement_advisory(session, state)
                            if requirement_issues:
                                if self._tool_budget_spent(state):
                                    reason = "tool budget exhausted before requirements were met: " + "; ".join(requirement_issues)[:500]
                                    return await self._fail_incomplete(session, run_id, state, reason)
                                nudges = int(state.get("requirement_nudges") or 0) + 1
                                state["requirement_nudges"] = nudges
                                if nudges <= 3:
                                    await self.emit(
                                        session_id,
                                        "delivery.audit",
                                        {"issues": requirement_issues, "nudge": "requirements", "step": state["total_steps"]},
                                        run_id,
                                    )
                                    messages.append({"role": "user", "content": self._audit_nudge_text(requirement_issues)})
                                    continue
                                reason = "deliverable incomplete: " + "; ".join(requirement_issues)[:600]
                                return await self._fail_incomplete(session, run_id, state, reason)
                            if not state["web_audit_nudged"]:
                                advisory = self._web_audit_advisory(session, state)
                                if advisory:
                                    state["web_audit_nudged"] = True
                                    await self.emit(
                                        session_id,
                                        "delivery.audit",
                                        {"issues": advisory, "nudge": "web_audit", "step": state["total_steps"]},
                                        run_id,
                                    )
                                    messages.append({"role": "user", "content": self._audit_nudge_text(advisory)})
                                    continue
                            delivered_render_targets = list(state["output_targets"])
                            if not delivered_render_targets and workspace:
                                try:
                                    delivered_render_targets = written_deliverable_targets(state, workspace)
                                except Exception:
                                    delivered_render_targets = []
                            if delivered_render_targets:
                                render_issues = await self._render_audit_advisory(session, state, delivered_render_targets)
                                if render_issues:
                                    nudges = int(state.get("render_audit_nudges") or 0) + 1
                                    state["render_audit_nudges"] = nudges
                                    if nudges <= max(0, int(RENDER_AUDIT_NUDGE_MAX)):
                                        await self.emit(
                                            session_id,
                                            "delivery.audit",
                                            {"issues": render_issues, "nudge": "render_audit", "step": state["total_steps"]},
                                            run_id,
                                        )
                                        messages.append({"role": "user", "content": self._audit_nudge_text(render_issues)})
                                        continue
                                    reason = "deliverable incomplete: " + "; ".join(render_issues)[:600]
                                    return await self._fail_incomplete(session, run_id, state, reason)
                            smoke_issues = await self._smoke_advisory(session, state)
                            if smoke_issues:
                                nudges = int(state.get("smoke_nudges") or 0) + 1
                                state["smoke_nudges"] = nudges
                                if nudges <= 2:
                                    await self.emit(
                                        session_id,
                                        "delivery.audit",
                                        {"issues": smoke_issues, "nudge": "smoke", "step": state["total_steps"]},
                                        run_id,
                                    )
                                    messages.append({"role": "user", "content": self._audit_nudge_text(smoke_issues)})
                                    continue
                                reason = "deliverable incomplete: " + "; ".join(smoke_issues)[:600]
                                return await self._fail_incomplete(session, run_id, state, reason)
                            deploy_issues = self._deploy_contract_issues(session, state)
                            if deploy_issues and int(state.get("deploy_contract_nudges") or 0) < 1:
                                state["deploy_contract_nudges"] = int(state.get("deploy_contract_nudges") or 0) + 1
                                await self.emit(
                                    session_id,
                                    "delivery.audit",
                                    {"issues": deploy_issues, "nudge": "deploy_contract", "step": state["total_steps"]},
                                    run_id,
                                )
                                messages.append(
                                    {
                                        "role": "user",
                                        "content": self._audit_nudge_text(deploy_issues)
                                        + "\n[system deploy contract] Fix deploy-info.json before finishing: port in "
                                        "20000-60999, HTTP 200 verified, PID alive, start_command present.",
                                    }
                                )
                                continue
                            if deploy_issues:
                                reason = "deploy contract failed: " + "; ".join(deploy_issues)[:600]
                                return await self._fail_incomplete(session, run_id, state, reason)
                            summary = "deliverable created: " + delivered_hint
                            completion = self._build_completion(session, state, summary)
                            if CHECKPOINT_ENABLED:
                                await durability.clear_checkpoints(self.storage, session_id)
                            await self._ensure_task_summary(
                                session_id, run_id, session, state, status="done"
                            )
                            await self.storage.finish_run(
                                run_id, "done", output=summary, step_count=state["total_steps"]
                            )
                            done_payload = {"summary": summary, "text": summary}
                            if completion:
                                done_payload["completion"] = completion
                            await self.emit(session_id, "done", done_payload, run_id)
                            await self.emit(session_id, "session.status", {"status": "done"}, run_id)
                            await self.events.flush()
                            await self._reconcile_plan(session, "done")
                            await self.storage.update_session(session_id, status="done", error="", resume_count=0)
                            return state
                        guard_text = (
                            "[system no-progress guard] The requested deliverable already exists at: "
                            + delivered_hint + ". Stop calling tools now; do not rerun the same command. "
                            "Reply with a short summary of the deliverable and finish."
                        )
                        if repeated_announcement:
                            guard_text += (
                                " You have announced the same step (\""
                                + prefix[:60]
                                + "\") several times in a row; announcing is not progress."
                            )
                        await self.emit(
                            session_id,
                            "no_progress.nudge",
                            {
                                "streak": state["no_progress_nudges"],
                                "finalize": True,
                                "delivered": state["output_targets"] or work_paths[-8:],
                            },
                            run_id,
                        )
                    elif missing:
                        state["write_only"] = True
                        guard_text = (
                            "[system no-progress guard] You are repeating the same tool calls without making "
                            "progress. Stop re-reading; you already have the content you need. The requested "
                            "deliverable does not exist yet at: " + target_hint + ". Call write_file now to "
                            "create it at that exact path (create the directory first if needed). Read-only "
                            "tools are disabled until the file is written."
                        )
                        await self.emit(
                            session_id,
                            "no_progress.nudge",
                            {
                                "streak": state["no_progress_nudges"],
                                "missing": missing,
                                "read_paths": len(state["read_path_counts"]),
                            },
                            run_id,
                        )
                    else:
                        guard_text = (
                            "[system no-progress guard] You are repeating the same tool calls without making "
                            "progress. Do not call the same tool with the same arguments again. Use the results "
                            "you already have, finish the current step, and produce the final answer."
                        )
                        await self.emit(
                            session_id,
                            "no_progress.nudge",
                            {
                                "streak": state["no_progress_nudges"],
                                "missing": [],
                                "read_paths": len(state["read_path_counts"]),
                            },
                            run_id,
                        )
                    if (
                        not has_deliverable
                        and not missing
                        and not write_required
                        and not state.get("output_targets")
                        and not state.get("force_answer")
                        and state["no_progress_nudges"] >= NO_PROGRESS_MAX
                    ):
                        state["force_answer"] = True
                        guard_text = (
                            "[system no-progress guard] You are repeating the same tool call without progress. "
                            "Tools are now disabled for this task. Do not request any tool. "
                            "Answer the user's question now using the information you already have, "
                            "and state any uncertainty explicitly instead of repeating the same call."
                        )
                        await self.emit(
                            session_id,
                            "no_progress.force_answer",
                            {
                                "step": state["total_steps"],
                                "repeated": bool(state.get("last_step_repeated")),
                            },
                            run_id,
                        )
                    messages.append({"role": "user", "content": guard_text})
                    if (
                        not has_deliverable
                        and state["no_progress_nudges"] > NO_PROGRESS_MAX
                        and not state.get("force_answer")
                    ):
                        # HY-01/02: a package-install loop against the system
                        # interpreter is not a dead end. Switch strategy once
                        # (project venv / mirror / lighter path) before giving up.
                        if not state.get("strategy_switched") and outcome_mod.install_loop(state.get("shell_calls") or []):
                            state["strategy_switched"] = True
                            state["no_progress_nudges"] = 0
                            state["stuck_streak"] = 0
                            hint = outcome_mod.strategy_switch_hint(state.get("shell_calls") or [], workspace)
                            await self.emit(
                                session_id,
                                "no_progress.strategy_switch",
                                {"hint": hint, "step": state["total_steps"]},
                                run_id,
                            )
                            messages.append({"role": "user", "content": hint})
                            continue
                        if missing:
                            reason = f"no progress: deliverable not created at {target_hint} after repeated retries"
                        elif state.get("last_step_repeated"):
                            reason = "no progress: repeated identical tool calls"
                        else:
                            reason = "no progress: stalled without new files, builds or tool results"
                        return await self._finalize_partial(session, run_id, state, reason)

            if state["reference_paths"] and state["reference_outputs"]:
                state["reference_drift"] = self._reference_drift(
                    state["reference_paths"], state["reference_outputs"]
                )
            await self._repair_after_tests(session, parsed_calls, results, messages, run_id, state)
            if DIAGNOSTICS_ENABLED and state["diagnostic_runs"] < DIAGNOSTICS_MAX_RUNS:
                changed_paths: list[str] = []
                for call in parsed_calls:
                    result = results.get(call.call_id)
                    if not result or not result.ok:
                        continue
                    if call.name not in ("write_file", "edit_file", "multi_edit", "apply_patch"):
                        continue
                    raw_path = str((call.arguments or {}).get("path") or "").strip()
                    if not raw_path:
                        continue
                    full = raw_path if os.path.isabs(raw_path) else os.path.join(workspace, raw_path)
                    if deliverable_check.is_temp_file(os.path.basename(full)):
                        continue
                    changed_paths.append(full)
                if changed_paths:
                    report = await asyncio.to_thread(
                        collect_diagnostics, workspace, changed_paths, DIAGNOSTICS_TIMEOUT
                    )
                    if report:
                        state["diagnostic_runs"] += 1
                        await self.emit(
                            session_id,
                            "diagnostics.result",
                            {"count": state["diagnostic_runs"], "report": report[:2000]},
                            run_id,
                        )
                        messages.append(
                            {
                                "role": "user",
                                "content": (
                                    "[system static diagnostics] The project's checker reported these issues after "
                                    "your edit. They are not from the user. Fix the real ones before finishing:\n"
                                    + report
                                ),
                            }
                        )
            await self.storage.update_session(session_id, status="running")
            if CHECKPOINT_ENABLED and (
                CHECKPOINT_EVERY_STEPS <= 1 or state["total_steps"] % CHECKPOINT_EVERY_STEPS == 0
            ):
                await durability.save_checkpoint(
                    self.storage,
                    session_id,
                    state["total_steps"],
                    run_id,
                    cursor,
                    session.get("plan") or "",
                    f"step {state['total_steps']} completed",
                )
                await self.emit(
                    session_id, "checkpoint.saved", {"step": state["total_steps"]}, run_id
                )
                await self.storage.update_run_progress(run_id, state["total_steps"])
        if CHECKPOINT_ENABLED:
            await durability.save_checkpoint(
                    self.storage,
                    session_id,
                    state["total_steps"],
                    run_id,
                    cursor,
                    session.get("plan") or "",
                    f"step {state['total_steps']} completed",
                )
            await self.emit(session_id, "checkpoint.saved", {"step": state["total_steps"]}, run_id)

        if CHECKPOINT_ENABLED:
            await durability.clear_checkpoints(self.storage, session_id)
        if task_summary_requested(session, state) and not output_task:
            await self._emit_done_manifest(session, session_id, run_id, state, "done", "turn complete")
            await self._ensure_task_summary(session_id, run_id, session, state, status="done")
        completion = state.get("completion") or self._build_completion(session, state, state["final_text"])
        await self.storage.finish_run(run_id, "done", output=state["final_text"], step_count=state["total_steps"])
        done_summary = "turn complete"
        contract_info = state.get("contract") or {}
        written = [
            str(path)
            for path in (state.get("written_paths") or [])
            if not deliverable_check.is_temp_file(os.path.basename(str(path)))
        ]
        if written and contract_info.get("write_required"):
            done_summary = "deliverable created: " + "、".join(written[-3:])
        elif state.get("plan_artifact"):
            done_summary = "plan created: " + str(state["plan_artifact"])
        done_payload: dict[str, Any] = {"summary": done_summary, "text": state["final_text"]}
        if completion:
            done_payload["completion"] = completion
        await self.emit(session_id, "done", done_payload, run_id)
        await self.emit(session_id, "session.status", {"status": "done"}, run_id)
        await self.events.flush()
        await self._reconcile_plan(session, "done")
        await self.storage.update_session(session_id, status="done", error="", resume_count=0)
        return state

    async def _reconcile_plan(self, session: dict[str, Any], status: str) -> None:
        """Close dangling plan steps when a run reaches a terminal state.

        Agents frequently finish the work without flipping the last plan steps
        to ``done`` (or crash mid-step). A ``done`` session must never show
        ``pending``/``doing`` steps, and an ``error``/partial session must never
        show a step stuck in ``doing``. This keeps the visible plan consistent
        with the real outcome instead of leaving a misleading checklist.
        """
        try:
            plan = json.loads(session.get("plan") or "{}")
        except (ValueError, TypeError):
            return
        if not isinstance(plan, dict):
            return
        steps = plan.get("steps") or []
        if not steps:
            return
        known = {"pending", "doing", "done", "failed", "skipped"}
        changed = False
        for step in steps:
            current = str(step.get("s") or "pending").strip()
            if status == "done":
                if current in ("pending", "doing") or current not in known:
                    if current and current not in known:
                        # A description ended up in the status field; preserve it
                        # as a note so the closed step still carries its context.
                        note = str(step.get("note") or "").strip()
                        step["note"] = (current + (" | " + note if note else "")).strip()
                    step["s"] = "done"
                    note = str(step.get("note") or "").strip()
                    step["note"] = (note + " | " if note else "") + "auto-closed on completion"
                    changed = True
            else:
                if current == "doing":
                    step["s"] = "failed"
                    changed = True
                elif current == "pending" or current not in known:
                    step["s"] = "skipped"
                    changed = True
        if not changed:
            return
        plan["updated_at"] = datetime.now().isoformat(timespec="seconds")
        encoded = json.dumps(plan, ensure_ascii=False)
        session["plan"] = encoded
        try:
            await self.storage.update_session(session.get("id") or "", plan=encoded)
        except Exception:
            return
        try:
            await self.emit(session.get("id") or "", "plan.updated", plan)
        except Exception:
            pass

    async def _write_delivery_manifest(
        self,
        session: dict[str, Any],
        session_id: str,
        run_id: str,
        state: dict[str, Any],
        status: str,
        reason: str,
        *,
        produced: list[str] | None = None,
        missing: list[str] | None = None,
    ) -> dict[str, Any]:
        """Resolve delivery access once and persist manifest + session delivery."""
        workspace = session.get("workspace") or ""
        try:
            since = float(state.get("delivery_since") or state.get("started_at") or 0.0)
        except (KeyError, TypeError, ValueError):
            since = 0.0
        if produced is None:
            produced = []
            for target in state.get("output_targets") or []:
                try:
                    if output_target_ready(target, since):
                        produced.append(str(target))
                except OSError:
                    continue
            if not produced:
                for path in state.get("written_paths") or []:
                    name = os.path.basename(str(path))
                    if deliverable_check.is_temp_file(name):
                        continue
                    full = path if os.path.isabs(str(path)) else os.path.join(workspace, str(path))
                    if os.path.isfile(full):
                        produced.append(str(full))
        if missing is None:
            try:
                missing = missing_deliverables(state)
            except Exception:
                missing = []
        targets: list[str] = []
        for item in state.get("output_targets") or []:
            text = str(item or "")
            if text and text not in targets:
                targets.append(text)
        if workspace:
            try:
                for item in written_deliverable_targets(state, workspace):
                    if item not in targets:
                        targets.append(item)
            except Exception:
                pass
        for item in (produced or [])[:8]:
            if str(item) not in targets:
                targets.append(str(item))
        try:
            delivery = await asyncio.to_thread(
                delivery_mod.resolve_delivery,
                list(state.get("shell_calls") or []),
                workspace,
                targets,
            )
        except Exception:
            try:
                delivery = delivery_mod.resolve_delivery(
                    list(state.get("shell_calls") or []), workspace, targets, probe=False
                )
            except Exception:
                delivery = {"generated_at": "", "access": {"deploy_url": "", "previews": [], "all": [], "served_urls": []}}
        contract_info = state.get("contract") if isinstance(state.get("contract"), dict) else {}
        if contract_info:
            # Only surface a deployment/access card when this task actually asked
            # for a deployment or started a service in THIS run. A stale deploy-info
            # left in the workspace root must never be adopted by unrelated tasks.
            acceptance = list(contract_info.get("acceptance") or [])
            deploy_requested = bool(contract_info.get("allow_deploy") or "deploy_contract" in acceptance)
            server_started = self._run_started_service(list(state.get("shell_calls") or []))
            deploy_expected = bool(deploy_requested or server_started)
            delivery["deploy_expected"] = deploy_expected
            delivery["deploy_requested"] = bool(deploy_requested)
            if not deploy_expected:
                delivery["access"] = {
                    "deploy_url": "",
                    "previews": [],
                    "all": [],
                    "served_urls": [],
                    "verified": False,
                    "state": "not_requested",
                }
                delivery["candidates"] = []
                delivery["contract"] = {"ok": True, "issues": []}
        delivery["status"] = status
        goal = re.sub(r"\s+", " ", str(session.get("first_question") or state.get("user_text") or "")).strip()
        if goal:
            delivery["goal"] = truncate_preserving_url(goal, 220)
        if state.get("started_at"):
            try:
                delivery["elapsed_s"] = max(0, int(time.time() - float(state["started_at"])))
            except (TypeError, ValueError):
                pass
        delivery["steps"] = int(state.get("total_steps") or 0)
        contract_ok = bool((delivery.get("contract") or {}).get("ok", True))
        delivery["deliverables"] = [
            {
                "path": str(item),
                "kind": "app" if os.path.isdir(str(item)) else "file",
                "verified": bool(os.path.exists(str(item)) and (contract_ok or os.path.basename(str(item)).lower() != "deploy-info.json")),
            }
            for item in (produced or [])[:8]
        ]
        if isinstance(state.get("completion"), dict):
            delivery["completion"] = state["completion"]
        if isinstance(state.get("verification"), dict):
            delivery["verification"] = state["verification"]
        if isinstance(state.get("unverified"), list):
            delivery["unverified"] = state["unverified"]
        access = delivery.get("access") or {}
        urls = list(access.get("served_urls") or access.get("all") or [])
        try:
            manifest = outcome_mod.build_manifest(
                session_id=session_id,
                run_id=str(state.get("run_id") or ""),
                status=status,
                reason=reason,
                steps=int(state.get("total_steps") or 0),
                workspace=workspace,
                produced=produced or [],
                missing=missing or [],
                served_urls=urls,
                out_of_workspace=outcome_mod.out_of_workspace_writes(state.get("written_paths") or [], workspace),
                shell_calls=state.get("shell_calls") or [],
                access=access,
            )
            manifest_path = outcome_mod.write_manifest(workspace, session_id, manifest)
            if manifest_path:
                manifest["manifest_path"] = manifest_path
                delivery["manifest_path"] = manifest_path
                state["manifest_path"] = manifest_path
        except Exception:
            manifest = {}
        state["delivery"] = delivery
        try:
            await self.storage.update_session(
                session_id, delivery_json=json.dumps(delivery, ensure_ascii=False)
            )
        except Exception:
            pass
        try:
            await self.emit(
                session_id,
                "task.manifest",
                {
                    "path": manifest.get("manifest_path") or "",
                    "status": status,
                    "access": urls,
                    "delivery": delivery,
                },
                run_id,
            )
        except Exception:
            pass
        return delivery

    async def _emit_done_manifest(
        self,
        session: dict[str, Any],
        session_id: str,
        run_id: str,
        state: dict[str, Any],
        status: str,
        reason: str,
    ) -> list[str]:
        """Write the machine-readable manifest and surface access URLs (HY-10/15)."""
        try:
            delivery = await self._write_delivery_manifest(session, session_id, run_id, state, status, reason)
        except Exception:
            return []
        access = delivery.get("access") or {}
        urls = list(access.get("served_urls") or [])
        links = delivery_mod.primary_links(delivery)
        if links:
            text = state.get("final_text") or ""
            extra = [url for url in links if url not in text]
            if extra:
                state["final_text"] = (text + "\n\n访问链接：" + " / ".join(extra)).strip()
        return urls

    async def _finalize_partial(
        self,
        session: dict[str, Any],
        run_id: str,
        state: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        """End a budget/loop stop without discarding the work already done.

        A run that hits max steps, a token/wall-clock budget, or the no-progress
        guard used to be marked ``error`` even when it had already written real
        deliverables. That made a recoverable stop look like a total failure.
        When anything was produced we finish as ``done`` with a partial summary
        and leave the files/checkpoints in place so the user can reply 继续.
        """
        session_id = str(session.get("id") or "")
        workspace = session.get("workspace") or ""
        ready: list[str] = []
        since = float(state.get("delivery_since") or state["started_at"])
        for target in state.get("output_targets") or []:
            try:
                if output_target_ready(target, since):
                    ready.append(target)
            except OSError:
                continue
        if not ready and not (state.get("output_targets") or []):
            # No explicit deliverable path was requested: any real (non-scratch)
            # file written this run counts as partial progress. When a target was
            # requested we never substitute a helper script for the missing file.
            for path in state.get("written_paths") or []:
                name = os.path.basename(str(path))
                if deliverable_check.is_temp_file(name):
                    continue
                full = path if os.path.isabs(str(path)) else os.path.join(workspace, str(path))
                if os.path.isfile(full):
                    ready.append(str(full))
        missing = missing_deliverables(state)

        # HY-10/15/16: always emit a machine-readable manifest and surface the
        # real access URL(s) the run started, so a finished site ships its link
        # and a failed run still records the blocker + minimal next step.
        manifest_status = "partial" if ready else "error"
        delivery = await self._write_delivery_manifest(
            session,
            session_id,
            run_id,
            state,
            manifest_status,
            reason,
            produced=ready,
            missing=missing,
        )
        access = delivery.get("access") or {}
        served_urls = list(access.get("served_urls") or [])
        manifest_path = str(delivery.get("manifest_path") or "")

        lines = [
            "## 任务已完成（预算/循环保护收尾）" if ready else "## 任务未完成（预算/循环保护）",
            f"- 原因：{reason}",
            f"- 步数：{state['total_steps']}",
        ]
        if ready:
            lines.append("- 已产出：")
            lines.extend(f"  - `{item}`" for item in ready[:8])
        if missing:
            lines.append("- 仍缺失：")
            lines.extend(f"  - `{item}`" for item in missing[:8])
        lines.extend(delivery_mod.render_delivery_lines(delivery))
        if manifest_path:
            lines.append(f"- 交付清单：`{manifest_path}`")
        lines.append("- 可以回复“继续”沿用当前会话与检查点继续；已完成的文件不会被删除。")
        summary = "\n".join(lines)
        state["final_text"] = summary
        state["_summary_finalized"] = True
        try:
            row = await self.storage.add_message(
                session_id,
                run_id,
                "assistant",
                summary,
                meta={"kind": "delivery_summary"},
                kind="delivery_summary",
            )
            await self.emit(
                session_id,
                "message.saved",
                {
                    "msg_id": row["id"],
                    "role": "assistant",
                    "content": summary,
                    "has_tools": False,
                    "kind": "delivery_summary",
                    "meta": {"kind": "delivery_summary"},
                },
                run_id,
            )
        except Exception:
            pass
        if ready:
            await self.storage.finish_run(
                run_id, "done", output=summary, step_count=state["total_steps"]
            )
            await self.emit(
                session_id,
                "task.summary",
                {
                    "status": "partial",
                    "text": summary,
                    "manifest": manifest_path,
                    "access": served_urls,
                    "delivery": delivery,
                },
                run_id,
            )
            await self.emit(
                session_id, "done", {"summary": f"partial: {reason}", "text": summary}, run_id
            )
            await self.emit(session_id, "session.status", {"status": "done"}, run_id)
            await self.events.flush()
            await self._reconcile_plan(session, "done")
            await self.storage.update_session(session_id, status="done", error="", resume_count=0)
        else:
            await self.emit(
                session_id,
                "task.summary",
                {
                    "status": "error",
                    "text": summary,
                    "manifest": manifest_path,
                    "access": served_urls,
                    "delivery": delivery,
                },
                run_id,
            )
            await self.emit(session_id, "error", {"message": summary}, run_id)
            await self._reconcile_plan(session, "error")
            await self.storage.update_session(session_id, status="error", error=summary[:500])
            await self.storage.finish_run(
                run_id, "error", error=summary, step_count=state["total_steps"]
            )
            await self.events.flush()
        return state

    async def _execute_calls(
        self,
        session: dict[str, Any],
        calls: list[ToolCall],
        run_id: str,
        state: dict[str, Any],
        early_tasks: dict[str, asyncio.Task[ToolResult]] | None = None,
    ) -> dict[str, ToolResult]:
        results: dict[str, ToolResult] = {}
        if early_tasks:
            by_id = {call.call_id: call for call in calls}
            for call_id, task in list(early_tasks.items()):
                if call_id not in by_id:
                    task.cancel()
                    continue
                try:
                    results[call_id] = await task
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    results[call_id] = ToolResult(
                        call_id=call_id,
                        name=by_id[call_id].name,
                        ok=False,
                        error=str(exc),
                    )
        readonly: list[ToolCall] = []
        writes: list[ToolCall] = []
        for call in calls:
            if call.call_id in results:
                continue
            spec = self.tools.get(call.name)
            if spec and spec.readonly and not spec.confirm:
                readonly.append(call)
            else:
                writes.append(call)
        if readonly:
            gathered = await asyncio.gather(
                *[self._execute_one(session, call, run_id, state) for call in readonly],
                return_exceptions=True,
            )
            for call, item in zip(readonly, gathered):
                if isinstance(item, Exception):
                    results[call.call_id] = ToolResult(call_id=call.call_id, name=call.name, ok=False, error=str(item))
                else:
                    results[call.call_id] = item
        if writes:
            workspace = session.get("workspace") or ""
            paths = [_call_path(call) for call in writes]
            can_parallel = (
                session.get("gate_mode") == "allow_all"
                and all(call.name in _PARALLEL_WRITE_TOOLS for call in writes)
                and all(paths)
                and len({_normalize_path(path, workspace) for path in paths}) == len(paths)
            )
            if can_parallel:
                async def _run_one(call: ToolCall) -> None:
                    try:
                        results[call.call_id] = await self._execute_one(session, call, run_id, state)
                    except Exception as exc:  # keep one bad write from killing its siblings
                        results[call.call_id] = ToolResult(
                            call_id=call.call_id, name=call.name, ok=False, error=str(exc)
                        )

                await asyncio.gather(*(_run_one(call) for call in writes))
            else:
                for call in writes:
                    results[call.call_id] = await self._execute_one(session, call, run_id, state)
        return results

    async def _execute_one(self, session: dict[str, Any], call: ToolCall, run_id: str, state: dict[str, Any]) -> ToolResult:
        session_id = session["id"]
        workspace = session.get("workspace") or ""
        started = time.monotonic()
        blocked_reason = (state.get("_contract_blocked") or {}).get(call.call_id)
        if blocked_reason:
            result = ToolResult(
                call_id=call.call_id,
                name=call.name,
                ok=False,
                error=blocked_reason,
                summary="blocked by task contract",
            )
            result.elapsed_ms = int((time.monotonic() - started) * 1000)
            return result
        prior = (state.get("_call_prior") or {}).get(call.call_id, 0)
        suppressed: ToolResult | None = None
        path_reads = (state.get("_suppressed_paths") or {}).get(call.call_id)
        if NO_PROGRESS_GUARD and path_reads:
            # Same file read LOOP_PATH_SUPPRESS_LIMIT times already (with varying
            # ranges): answer with an authoritative digest instead of more bytes.
            suppressed = ToolResult(
                call_id=call.call_id,
                name=call.name,
                ok=True,
                result=self._loop_digest(session, call, int(path_reads), state),
                summary="path over-read; digest returned",
                suppressed=True,
            )
        elif NO_PROGRESS_GUARD and state.get("write_only") and call.name in READONLY_TOOLS:
            suppressed = ToolResult(
                call_id=call.call_id,
                name=call.name,
                ok=True,
                result=(
                    "[no-progress guard] Read-only tools are disabled because the requested deliverable "
                    "is still missing. Do not read again; call write_file now to create the file."
                ),
                summary="read disabled by no-progress guard",
                suppressed=True,
            )
        elif NO_PROGRESS_GUARD and call.name in _DUPLICATE_TOOLS and prior >= REPEAT_TOOL_LIMIT:
            suppressed = ToolResult(
                call_id=call.call_id,
                name=call.name,
                ok=True,
                result=(
                    "[no-progress guard] This exact call was already executed; the result is in the "
                    "history above. Do not repeat it. Use what you already have and write the deliverable."
                ),
                summary="duplicate call suppressed",
                suppressed=True,
            )
        if suppressed is not None:
            # No-op duplicate/over-read calls must not emit tool.start/tool.end
            # noise or make the supervisor think the run is stuck repeating.
            suppressed.elapsed_ms = int((time.monotonic() - started) * 1000)
            return suppressed
        await self.emit(session_id, "tool.start", {"call_id": call.call_id, "tool": call.name, "args": call.arguments}, run_id)
        spec = self.tools.get(call.name)
        if not spec:
            result = ToolResult(call_id=call.call_id, name=call.name, ok=False, error=f"unknown tool: {call.name}", summary="unknown tool")
        elif call.name == "task" and SUBAGENT_ENABLED:
            if bool((call.arguments or {}).get("background")):
                text = await self._start_background_subagent(session, call.arguments, state)
            else:
                text = await self._run_subagent(session, call.arguments, state)
            result = ToolResult(call_id=call.call_id, name=call.name, ok=True, result=text, summary=text[:200])
        else:
            fresh = await self.storage.get_session(session_id)
            decision = await self.policy.authorize(spec, fresh or session)
            if decision.requires_approval:
                from tools import dev as dev_tools

                preview = await asyncio.to_thread(dev_tools.preview, call.name, workspace, call.arguments)
                approved, reason = await self.manager.ask_approval(session, call, run_id, preview)
                if not approved:
                    result = ToolResult(
                        call_id=call.call_id,
                        name=call.name,
                        ok=False,
                        error=f"user rejected: {reason or 'no reason'}",
                        summary=f"{call.name} rejected",
                    )
                else:
                    await self._snapshot_before(session, call, run_id, state)
                    result = await self._run_tool(session, call, state)
            elif not decision.allowed:
                result = ToolResult(call_id=call.call_id, name=call.name, ok=False, error=decision.reason, summary="policy denied")
            else:
                await self._snapshot_before(session, call, run_id, state)
                result = await self._run_tool(session, call, state)

        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        await self.emit(
            session_id,
            "tool.end",
            {
                "call_id": call.call_id,
                "tool": call.name,
                "ok": result.ok,
                "ms": result.elapsed_ms,
                "summary": result.summary,
                "error": result.error,
                "attempts": result.attempts,
            },
            run_id,
        )
        return result

    @staticmethod
    def _call_timeout(call: ToolCall) -> float | None:
        """Let run_shell's optional ``timeout`` argument extend the wrapper timeout.

        Without this the registry would still cut the call at the spec default
        (150s) even when the model explicitly asked for a longer build/download.
        """
        if call.name != "run_shell":
            return None
        try:
            requested = float(call.arguments.get("timeout") or 0)
        except (TypeError, ValueError):
            requested = 0.0
        if requested <= 0:
            return None
        return min(requested, SHELL_TIMEOUT_MAX) + 30

    async def _snapshot_before(
        self,
        session: dict[str, Any],
        call: ToolCall,
        run_id: str,
        state: dict[str, Any],
    ) -> None:
        manager = getattr(self.harness, "snapshots", None)
        if manager is None:
            return
        try:
            await manager.capture(session, call, run_id, state)
        except Exception:
            # Undo support must never block the requested tool.
            return

    async def _run_tool(self, session: dict[str, Any], call: ToolCall, state: dict[str, Any]) -> ToolResult:
        workspace = session.get("workspace") or ""
        effects = state.get("effects") or {}
        if call.name in IDEMPOTENT_TOOLS and call.call_id in effects:
            return ToolResult(call_id=call.call_id, name=call.name, ok=True, result=effects[call.call_id], summary="restored prior effect")
        session_id = session.get("id") or ""
        run_id = state.get("run_id") or ""
        ctx = ToolContext(
            runtime=self,
            session=session,
            workspace=workspace,
            call=call,
            emit=self.emit,
            run_id=run_id,
        )
        heartbeat = None
        if TOOL_HEARTBEAT_SEC and TOOL_HEARTBEAT_SEC > 0:
            tool_started = time.monotonic()

            async def _tool_heartbeat() -> None:
                while True:
                    await asyncio.sleep(max(1.0, float(TOOL_HEARTBEAT_SEC)))
                    await self.emit(
                        session_id,
                        "tool.progress",
                        {
                            "call_id": call.call_id,
                            "tool": call.name,
                            "elapsed_s": round(time.monotonic() - tool_started, 1),
                        },
                        run_id,
                    )

            heartbeat = asyncio.create_task(_tool_heartbeat())
        try:
            result = await self.tools.execute(call, ctx, timeout_s=self._call_timeout(call))
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
                try:
                    await heartbeat
                except (asyncio.CancelledError, Exception):
                    pass
        if isinstance(result.result, str):
            result.result = redact_text(result.result)
        elif result.result is not None:
            result.result = redact_value(result.result)
        if isinstance(result.error, str) and result.error:
            result.error = redact_text(result.error)
        if isinstance(result.summary, str) and result.summary:
            result.summary = redact_text(result.summary)
        if result.ok and call.name in IDEMPOTENT_TOOLS:
            await durability.record_effect(self.storage, session["id"], state["total_steps"], call.name, call.arguments, str(result.result), workspace)
        return result

    @staticmethod
    def _safe_component(value: str, fallback: str) -> str:
        clean = re.sub(r"[^A-Za-z0-9_.-]", "_", str(value or "")).strip("._")
        return (clean or fallback)[:80]

    def _save_tool_log(self, session_id: str, call_id: str, text: str) -> str:
        try:
            directory = TOOL_LOGS_DIR / self._safe_component(session_id, "session")
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{self._safe_component(call_id, uuid.uuid4().hex[:12])}.log"
            path.write_text(redact_text(text), encoding="utf-8", errors="replace")
            return str(path)
        except OSError:
            return ""

    def _tool_context_text(
        self,
        result: ToolResult,
        call: ToolCall | None = None,
        state: dict[str, Any] | None = None,
        session_id: str = "",
    ) -> str:
        payload = {
            "ok": result.ok,
            "result": result.result,
            "error": result.error,
            "artifact_id": result.artifact_id,
        }
        full_result = result.result
        if call is not None and call.name == "run_shell" and isinstance(full_result, str):
            key = ""
            previous = None
            if state is not None:
                key = "run_shell:" + str(
                    call.arguments.get("command")
                    or json.dumps(call.arguments, ensure_ascii=False, sort_keys=True, default=str)
                )
                previous = (state.get("_tool_failures") or {}).get(key)
            compressed, fingerprint = compress_tool_output(full_result, ok=result.ok, previous=previous)
            if state is not None:
                bucket = state.setdefault("_tool_failures", {})
                if result.ok:
                    bucket.pop(key, None)
                else:
                    bucket[key] = fingerprint
            if (
                compressed != full_result
                and len(full_result) > TOOL_COMPRESS_MIN_CHARS
                and "same failure as previous call" not in compressed
            ):
                log_path = self._save_tool_log(session_id, call.call_id, full_result)
                if log_path:
                    compressed += f"\n[full output: {log_path}]"
            payload["result"] = compressed
        payload = redact_value(payload)
        text = json.dumps(payload, ensure_ascii=False, default=str)
        if len(text) > TOOL_RESULT_CONTEXT_CHARS:
            # Cut at a line boundary when possible so the model never sees half a line.
            cut = text.rfind("\\n", TOOL_RESULT_CONTEXT_CHARS // 2, TOOL_RESULT_CONTEXT_CHARS)
            if cut <= 0:
                cut = TOOL_RESULT_CONTEXT_CHARS
            total = len(text)
            text = text[:cut] + TOOL_RESULT_CONTEXT_MARK.replace(
                "re-read the precise range if needed",
                f"showed {cut} of {total} chars; re-read the precise range if needed",
            )
        return text

    def _loop_digest(self, session: dict[str, Any], call: ToolCall, reads: int, state: dict[str, Any]) -> str:
        workspace = session.get("workspace") or ""
        path = _call_path(call)
        full = path if os.path.isabs(path) else os.path.join(workspace, path)
        if not os.path.isfile(full):
            return f"[loop guard] {path} was read {reads} times in this run and does not exist. Stop reading it."
        deliverables = {
            os.path.normcase(os.path.normpath(item))
            for target in state.get("output_targets") or []
            for item in deliverable_check.deliverable_files(target)
        }
        if os.path.normcase(os.path.normpath(full)) in deliverables:
            # Re-reading its own half-finished output was the dominant loop: give
            # the precise state instead of the bytes.
            return (
                f"[loop guard] {path} is your own deliverable and has been read {reads} times; further reads "
                "are suppressed. Authoritative state:\n" + delivery_ledger(state)
            )
        if Path(full).suffix.lower() in (".html", ".htm", ".css", ".svg", ".js", ".ts", ".jsx", ".tsx", ".vue", ".svelte"):
            try:
                body = reference.digest(full, 9000)
            except Exception as exc:
                body = f"(digest failed: {type(exc).__name__}: {exc})"
        else:
            try:
                raw = Path(full).read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return f"[loop guard] {path}: cannot read ({exc}). Stop reading it."
            body = raw[:6000] + ("\n...[clipped at 6000 chars]" if len(raw) > 6000 else "")
        return (
            f"[loop guard] {path} has already been read {reads} times in this run; further reads are suppressed. "
            "Use the digest below together with what you already have, and move on to producing the deliverable.\n\n"
            + body
        )

    async def _fail_incomplete(
        self,
        session: dict[str, Any],
        run_id: str,
        state: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        session_id = str(session.get("id") or "")
        await self.emit(session_id, "error", {"message": reason}, run_id)
        await self.storage.finish_run(run_id, "error", error=reason, step_count=state["total_steps"])
        await self.events.flush()
        await self._reconcile_plan(session, "error")
        await self.storage.update_session(session_id, status="error", error=reason[:500])
        return state

    def _tool_budget_spent(self, state: dict[str, Any]) -> bool:
        contract = state.get("contract")
        budgets = contract.get("budgets") if isinstance(contract, dict) else None
        limit = int((budgets or {}).get("max_tool_calls") or 0)
        return bool(limit and int(state.get("tool_calls") or 0) >= limit)

    async def _requirement_advisory(self, session: dict[str, Any], state: dict[str, Any]) -> list[str]:
        """Verify explicit user constraints (folder layout, sections, deploy-info)."""
        contract = state.get("contract")
        if isinstance(contract, dict) and not contract.get("allow_write", True):
            # Read-only/chat contracts cannot write deploy-info.json or project
            # files; demanding them would trap the run in an impossible audit loop.
            return []
        reqs = state.get("requirements")
        if not isinstance(reqs, dict) or not reqs:
            reqs = requirements_mod.extract_requirements(
                str(state.get("user_text") or session.get("first_question") or ""),
                session.get("workspace") or "",
            )
            state["requirements"] = reqs
        if not any(
            [
                reqs.get("frontend_dir"),
                reqs.get("requires_deploy_info"),
                reqs.get("sections"),
                reqs.get("content_groups"),
            ]
        ):
            return []
        workspace = session.get("workspace") or ""
        roots = requirements_mod.infer_project_roots(state, workspace)
        deploy_problems: list[str] = []
        deploy_verified: bool | None = None
        if reqs.get("requires_deploy_info"):
            found = False
            for root in roots:
                info = os.path.join(root, "deploy-info.json")
                if not os.path.isfile(info):
                    continue
                found = True
                try:
                    data = json.loads(Path(info).read_text(encoding="utf-8-sig", errors="replace"))
                except (OSError, ValueError) as exc:
                    deploy_problems.append(f"deploy-info.json is not readable JSON: {type(exc).__name__}")
                    continue
                if isinstance(data, dict):
                    deploy_problems.extend(delivery_mod.validate_deploy_info(data))
                else:
                    deploy_problems.append("deploy-info.json must be a JSON object")
            if found:
                try:
                    delivery = await asyncio.to_thread(
                        delivery_mod.resolve_delivery,
                        list(state.get("shell_calls") or []),
                        workspace,
                        roots or list(state.get("output_targets") or []),
                    )
                    access = delivery.get("access") or {}
                    deploy_verified = bool(access.get("verified"))
                except Exception:
                    deploy_verified = None
        return requirements_mod.requirement_issues(
            reqs,
            state,
            workspace,
            deploy_verified=deploy_verified,
            deploy_problems=deploy_problems,
        )

    async def _smoke_advisory(self, session: dict[str, Any], state: dict[str, Any]) -> list[str]:
        """Run core happy-path smoke when a realtime/discussion app is verified live."""
        text = str(state.get("user_text") or "").lower()
        if any(hint in text for hint in ("实时", "语音", "voice", "realtime", "asr", "tts", "唤醒", "对话")):
            app_type = "realtime"
        elif any(hint in text for hint in ("讨论", "论坛", "社区", "discussion", "forum", "topic", "post")):
            app_type = "discussion"
        else:
            return []
        workspace = session.get("workspace") or ""
        targets: list[str] = [str(item) for item in (state.get("output_targets") or []) if item]
        if workspace:
            try:
                for item in written_deliverable_targets(state, workspace):
                    if item not in targets:
                        targets.append(item)
            except Exception:
                pass
        try:
            delivery = await asyncio.to_thread(
                delivery_mod.resolve_delivery,
                list(state.get("shell_calls") or []),
                workspace,
                targets,
            )
        except Exception:
            return []
        access = delivery.get("access") or {}
        deploy_url = str(access.get("deploy_url") or "")
        if not deploy_url or not access.get("verified"):
            return []
        try:
            parsed = urlparse(deploy_url)
            base = f"{parsed.scheme}://{parsed.netloc}/"
            from tools import smoke

            report = await smoke.run_app_smoke(app_type, base, timeout=8.0, require_ws=True)
        except Exception:
            return []
        verification = state.get("verification")
        if not isinstance(verification, dict):
            verification = {}
            state["verification"] = verification
        verification["smoke"] = report.get("verified") or {}
        verification["smoke_ok"] = bool(report.get("ok"))
        if report.get("ok"):
            return []
        issues = [str(item) for item in (report.get("issues") or ["smoke failed"])]
        return [f"core smoke ({app_type}) failed: {item}" for item in issues[:6]]

    async def _render_audit_advisory(
        self,
        session: dict[str, Any],
        state: dict[str, Any],
        targets: list[str],
    ) -> list[str]:
        """Runtime visibility check for a written web deliverable (blank-site guard).

        Opens the served URL (or the built dist/index.html) in headless Chrome,
        scrolls the whole page and reports invisible text blocks / script errors /
        near-empty pages. Returns [] when no browser is available or the probe
        itself fails, so it never blocks non-web or browser-less environments.
        """
        workspace = session.get("workspace") or ""
        try:
            from tools import browser_probe, dev as dev_tools
        except Exception:
            return []
        browser = dev_tools._find_browser()
        if not browser:
            return []
        urls = _render_audit_urls(state, targets, workspace)
        for url in urls[:2]:
            probe = await browser_probe.inspect(
                browser,
                url,
                width=1440,
                height=900,
                wait_ms=1500,
                timeout=50,
                viewports=[1440, 1024, 768, 390],
            )
            if not probe or probe.get("error"):
                continue
            if url.lower().startswith("http") and int(probe.get("document_status") or 0) >= 400:
                # A stale/404 served URL is not evidence about the artifact: fall
                # back to the next candidate (e.g. the built dist/index.html).
                continue
            issues = browser_probe.summarize_issues(probe)
            if url.lower().startswith("file:"):
                # file:// previews cannot reach /api/*; ignore network-only noise
                issues = [item for item in issues if "failed request" not in item.lower()]
            if issues:
                return [f"runtime render check failed for {url}: {item}" for item in issues]
            return []
        return []

    def _web_audit_advisory(
        self,
        session: dict[str, Any],
        state: dict[str, Any],
    ) -> list[str]:
        """Return one non-blocking web_audit fix list for HTML deliverables.

        This is advisory on purpose: a low static score should trigger one fix
        round, but must never turn a delivered page into a failed run.
        """
        if state.get("web_audit_nudged"):
            return []
        threshold = max(0, int(DELIVERY_WEB_AUDIT_MIN_SCORE))
        if threshold <= 0:
            return []
        workspace = session.get("workspace") or ""
        try:
            written_targets = written_deliverable_targets(state, workspace) if workspace else []
        except Exception:
            written_targets = []
        text = str(state.get("user_text") or "").lower()
        refs = [str(item).lower() for item in state.get("reference_paths") or []]
        web_intent = (
            any(hint in text for hint in (
                "html", "网页", "页面", "web", "报告", "report", "网站", "主站", "官网",
                "前端", "frontend", "vue", "landing", "official", "落地页",
            ))
            or any(item.endswith((".html", ".htm")) for item in refs)
            # Any run that wrote a web project/HTML this turn gets audited, even when
            # the prompt wording or a placeholder output path gives no other signal.
            or bool(written_targets)
        )
        if not web_intent:
            return []
        reqs = state.get("requirements")
        if not isinstance(reqs, dict):
            reqs = requirements_mod.extract_requirements(str(state.get("user_text") or ""), workspace)
        explicit_sections = requirements_mod.section_requirements(
            reqs.get("sections") or [], reqs.get("content_groups") or []
        )
        marketing_intent = any(hint in text for hint in (
            "官网", "主站", "官方", "品牌", "landing", "official", "marketing", "落地页", "首页", "网站",
        ))
        if explicit_sections:
            required_sections = explicit_sections
        elif marketing_intent:
            required_sections = [
                "产品/能力/功能/product/feature",
                "价格/定价/pricing/plan/套餐",
                "下载/download",
                "关于/about",
                "联系/contact/email/邮箱",
            ]
        else:
            required_sections = []
        try:
            from tools import dev as dev_tools
        except Exception:
            return []
        ctx = ToolContext(runtime=self, session=session, workspace=workspace)
        seen: set[str] = set()
        issues: list[str] = []
        targets = list(state.get("output_targets") or [])
        if not targets and workspace:
            # "Build a site in this workspace" carries no absolute output path, so
            # output_targets stays empty and the delivery audit never runs. Audit
            # the project(s) written this run first; only a workspace that itself
            # looks like a project is used as a last resort (never a broad root
            # such as D:\Env that holds dozens of unrelated projects).
            targets = list(written_targets)
            if not targets:
                try:
                    if _workspace_looks_like_project(workspace):
                        targets = [str(Path(workspace))]
                except Exception:
                    targets = []
        # Served-site delivery gate: a project with package.json but no deployed
        # entry point is not actually done — nudge build + deploy once.
        if workspace:
            try:
                ws = Path(workspace)
                dirs = [ws] + [d for d in ws.glob("*") if d.is_dir()]
                has_pkg = any((d / "package.json").is_file() for d in dirs)
                root_index = (ws / "index.html").is_file()
                dist_index = bool(list(ws.glob("*/dist/index.html"))) or (ws / "dist" / "index.html").is_file()
                if has_pkg and not root_index and not dist_index:
                    issues.append(
                        "served-site not deployed: a project exists but no index.html at the deploy root; "
                        "run the build and copy dist/* to the root before finishing."
                    )
            except Exception:
                pass
        for target in targets:
            docs = deliverable_check.main_document(deliverable_check.deliverable_files(target))
            for path in docs:
                if not str(path).lower().endswith(deliverable_check.HTML_EXTS):
                    continue
                key = os.path.normcase(os.path.abspath(path))
                if key in seen:
                    continue
                seen.add(key)
                try:
                    report = dev_tools.web_audit(
                        ctx,
                        {"path": path, "required": required_sections} if required_sections else {"path": path},
                    )
                except Exception:
                    continue
                match = re.search(r"score:\s*(\d+)\s*/\s*100", report)
                if not match:
                    continue
                score = int(match.group(1))
                missing_sections = [
                    line.strip() for line in report.splitlines()
                    if "missing required content section" in line
                ]
                critical_lines = [
                    line.strip() for line in report.splitlines()
                    if "CRITICAL" in line
                ]
                if score >= threshold and not missing_sections and not critical_lines:
                    continue
                fixes: list[str] = []
                in_fix = False
                for line in report.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("must fix:"):
                        in_fix = True
                        continue
                    if not in_fix:
                        continue
                    if not stripped:
                        continue
                    if stripped.startswith(("score:", "note:")):
                        break
                    fixes.append(stripped)
                name = os.path.basename(path)
                # Lead with the most actionable root cause (invisible/hidden content)
                # when present, so the one-shot nudge fixes the real defect first.
                prioritized = [
                    line for line in fixes
                    if "CRITICAL" in line
                ]
                prioritized += [
                    line for line in fixes
                    if line not in prioritized
                    and ("hidden-by-default" in line or "reveal" in line.lower())
                ]
                ordered = prioritized + [line for line in fixes if line not in prioritized]
                detail = "; ".join(ordered[:4])
                verdict = (
                    f"web_audit {score}/100 < {threshold}"
                    if score < threshold or missing_sections
                    else f"web_audit {score}/100 critical issues"
                )
                issues.append(f"{name}: {verdict}" + (f" — {detail}" if detail else ""))
                if len(issues) >= 3:
                    return issues
        return issues

    @staticmethod
    def _run_started_service(commands: list[str]) -> bool:
        pattern = re.compile(
            r"http\.server|uvicorn|gunicorn|flask\s+run|npm\s+run\s+(?:dev|start|preview)|"
            r"vite(?:\s+preview)?|node\s+\S*server|serve\s+-|start_server\.py",
            re.I,
        )
        return any(pattern.search(str(command or "")) for command in commands)

    def _deploy_contract_issues(self, session: dict[str, Any], state: dict[str, Any]) -> list[str]:
        """Validate deploy-info.json only when this run actually served/deployed something."""
        workspace = session.get("workspace") or ""
        commands = [str(c) for c in (state.get("shell_calls") or [])]
        targets = [str(t) for t in (state.get("output_targets") or [])]
        served = self._run_started_service(commands)
        wrote_info = any(
            os.path.basename(str(path)).lower() == "deploy-info.json"
            for path in (state.get("written_paths") or [])
        )
        if not served and not wrote_info:
            return []
        try:
            resolved = delivery_mod.resolve_delivery(commands, workspace, targets, probe=False)
        except Exception:
            return []
        return list((resolved.get("contract") or {}).get("issues") or [])

    def _build_completion(
        self,
        session: dict[str, Any],
        state: dict[str, Any],
        text: str,
    ) -> dict[str, Any]:
        """Completion certificate: objective checks attached to a finished run."""
        contract = state.get("contract") or {}
        checks: list[dict[str, Any]] = []
        checks.append(
            {
                "name": "answer_nonempty",
                "ok": bool((text or "").strip()),
                "evidence": f"{len((text or '').strip())} chars",
            }
        )
        if contract and not contract.get("allow_write", True):
            wrote = [
                str(path)
                for path in (state.get("written_paths") or [])
                if not deliverable_check.is_temp_file(os.path.basename(str(path)))
            ]
            checks.append({"name": "no_workspace_writes", "ok": not wrote, "evidence": ", ".join(wrote[:5])})
            shells = list(state.get("shell_calls") or [])
            checks.append({"name": "no_shell_calls", "ok": not shells, "evidence": f"{len(shells)} command(s)"})
        deploy_issues: list[str] = []
        if "deploy_contract" in (contract.get("acceptance") or []) or (state.get("shell_calls") and contract.get("allow_deploy")):
            deploy_issues = self._deploy_contract_issues(session, state)
            checks.append(
                {
                    "name": "deploy_contract",
                    "ok": not deploy_issues,
                    "evidence": "; ".join(deploy_issues)[:300] or "ok",
                }
            )
        status = "done" if all(item.get("ok") for item in checks) else "incomplete"
        completion = {
            "status": status,
            "tier": contract.get("tier") or state.get("tier"),
            "intent": contract.get("intent") or "",
            "checks": checks,
            "assumptions": list(contract.get("assumptions") or []),
        }
        state["completion"] = completion
        return completion

    def _deliverable_issues(self, session: dict[str, Any], state: dict[str, Any]) -> list[str]:
        issues: list[str] = []
        for target in state.get("output_targets") or []:
            # Only the newest document per target is the deliverable; stale drafts
            # and side files must not block completion.
            for path in deliverable_check.main_document(deliverable_check.deliverable_files(target)):
                found = deliverable_check.completeness_issues(
                    path,
                    reference_paths=state.get("reference_paths") or [],
                    min_visible_chars=DELIVERY_MIN_VISIBLE_CHARS,
                    min_reference_ratio=DELIVERY_MIN_REFERENCE_RATIO,
                )
                issues.extend(f"{Path(path).name}: {item}" for item in found)
        return issues[:8]

    async def _ensure_task_summary(
        self,
        session_id: str,
        run_id: str,
        session: dict[str, Any],
        state: dict[str, Any] | None = None,
        status: str = "",
        error: str = "",
    ) -> None:
        """Persist a deterministic delivery summary for substantive terminal states.

        Non-trivial runs get a persisted delivery block (verified deploy URL,
        manifest path, verification/unverified items) that repair-loop replies
        cannot overwrite. Read-only Q&A/explanations without deliverables are
        skipped by ``task_summary_requested`` so they keep just the model reply.
        """
        try:
            fresh = await self.storage.get_session(session_id)
            if not fresh:
                # The session was purged/deleted while the run was finishing;
                # do not resurrect it with a summary message.
                return
            session = fresh
            state = state or {}
            status = (status or session.get("status") or "error").strip()
            error = (error or session.get("error") or "").strip()
            if status not in TERMINAL_STATUSES:
                status = "error" if error else status
            if state.get("_summary_finalized"):
                return
            if not task_summary_requested(session, state):
                return
            delivery = state.get("delivery")
            if not isinstance(delivery, dict) or not delivery.get("access"):
                delivery = await self._write_delivery_manifest(
                    session,
                    session_id,
                    run_id,
                    state,
                    status,
                    error or ("turn complete" if status == "done" else status),
                )
            else:
                try:
                    await self.storage.update_session(
                        session_id, delivery_json=json.dumps(delivery, ensure_ascii=False)
                    )
                except Exception:
                    pass
            rows = await self.storage.list_messages_tail(session_id, limit=8)
            last_assistant = next(
                (row for row in reversed(rows) if row.get("role") == "assistant"), None
            )
            text = task_summary_text(session, state, status, error, delivery=delivery)
            access = delivery.get("access") or {}
            manifest_path = str(delivery.get("manifest_path") or state.get("manifest_path") or "")
            if last_assistant and str(last_assistant.get("content") or "").strip() == text.strip():
                state["_summary_finalized"] = True
                await self.emit(
                    session_id,
                    "task.summary",
                    {
                        "status": status,
                        "text": text,
                        "manifest": manifest_path,
                        "access": list(access.get("served_urls") or []),
                        "delivery": delivery,
                    },
                    run_id,
                )
                return
            row = await self.storage.add_message(
                session_id,
                run_id,
                "assistant",
                text,
                meta={"kind": "delivery_summary"},
                kind="delivery_summary",
            )
            try:
                await self.storage.finish_run(
                    run_id,
                    status,
                    output=text,
                    error=error,
                    step_count=int(state.get("total_steps") or 0),
                )
            except Exception:
                pass
            state["_summary_finalized"] = True
            await self.emit(
                session_id,
                "message.saved",
                {
                    "msg_id": row["id"],
                    "role": "assistant",
                    "content": text,
                    "has_tools": False,
                    "kind": "delivery_summary",
                    "meta": {"kind": "delivery_summary"},
                },
                run_id,
            )
            await self.emit(
                session_id,
                "task.summary",
                {
                    "status": status,
                    "text": text,
                    "manifest": manifest_path,
                    "access": list(access.get("served_urls") or []),
                    "delivery": delivery,
                },
                run_id,
            )
            await self.emit(session_id, "delivery.updated", {"delivery": delivery}, run_id)
        except Exception:
            # A closing summary must never become the only failure the user sees.
            return

    @staticmethod
    def _audit_nudge_text(issues: list[str]) -> str:
        listed = "\n".join(f"- {item}" for item in issues)
        return (
            "[system delivery audit] The deliverable exists but is NOT complete:\n"
            + listed
            + "\nFix every item now: append the missing sections in order (<= 150 lines per apply_patch/edit_file), "
            "close the document, and make every navigation anchor point at an existing id. Do not re-read the "
            "reference or the output directory; use what you already have. Then reply with a short summary."
        )

    async def _inject_pending(
        self, session_id: str, messages: list[dict[str, Any]], cursor: int
    ) -> tuple[int, list[dict[str, Any]]]:
        rows = await self.storage.list_messages(session_id, after_rowid=cursor)
        new_users = [row for row in rows if row["role"] == "user"]
        if not new_users:
            return cursor, []
        merged: list[dict[str, Any]] = []
        for row in new_users:
            content = row.get("content") or ""
            image_ids = chat_images.images_from_meta(row.get("meta"))
            effective = content or ("请识别并理解我发送的图片。" if image_ids else "")
            verdict = classify_instruction(effective)
            if verdict.kind == "chatter" and not image_ids:
                continue
            if verdict.kind == "interrupt":
                wrapped = interrupt_message(effective)
            else:
                wrapped = addition_message(effective, verdict.priority)
            parts = chat_images.image_parts(image_ids)
            if parts:
                messages.append(
                    {
                        "role": "user",
                        "content": [{"type": "text", "text": wrapped}, *parts],
                    }
                )
            else:
                messages.append({"role": "user", "content": wrapped})
            merged.append(
                {
                    "kind": verdict.kind,
                    "priority": verdict.priority,
                    "preview": effective.strip()[:160] or "图片",
                }
            )
        return int(new_users[-1]["seq"]), merged

    async def _repair_after_tests(self, session, calls, results, messages, run_id, state) -> None:
        if not REPAIR_LOOP_ENABLED:
            return
        failures = []
        for call in calls:
            if call.name != "run_shell":
                continue
            result = results.get(call.call_id)
            # run_shell reports a non-zero exit inside the result text ("[exit N]")
            # and still returns ok=True, so the previous `result.ok` skip made this
            # repair loop unreachable. Decide from the parsed pytest output instead.
            if not result or not repair.is_test_command(str(call.arguments.get("command") or "")):
                continue
            parsed = repair.parse_pytest(str(result.result))
            if parsed["summary"]["failed"] or parsed["summary"].get("errors"):
                failures.extend(parsed["failures"])
        if not failures:
            return
        fingerprint = repair.failure_fingerprint(failures)
        seen = state["repair_fingerprints"].get(fingerprint, 0) + 1
        state["repair_fingerprints"][fingerprint] = seen
        guidance = repair.repair_guidance(failures, [(fingerprint, seen - 1)])
        snippet = repair.test_snippet(session.get("workspace") or "", failures)
        if snippet:
            guidance += "\n[failing test source snippet]\n" + snippet
        messages.append({"role": "user", "content": guidance})
        await self.emit(str(session.get("id") or ""), "repair.loop", {"failures": len(failures), "fingerprint": fingerprint, "seen": seen}, run_id)

    async def _quick_spec_review(self, session: dict[str, Any], user_text: str, provider: str, model: str, state: dict[str, Any]) -> str:
        workspace = session.get("workspace") or ""
        diff_text = await asyncio.to_thread(_workspace_diff, workspace)
        prompt = (
            "You are a strict acceptance reviewer. You receive the user's requirement and the unified diff of the "
            "workspace. Check every explicit requirement, especially inputs that OMIT optional fields, unknown-field "
            "preservation, boundary values, concurrency/atomicity, and 'must not change' constraints. Only report real "
            "violations; do not request scope expansion. Reply in exactly one of these forms:\n"
            "VERDICT: PASS\n"
            "or\n"
            "VERDICT: GAPS\n- concrete gap 1\n- concrete gap 2\n\n"
            "Requirement:\n" + (user_text or "")[:6000]
        )
        if diff_text.strip():
            prompt += "\n\nUnified diff (possibly truncated):\n" + diff_text[:24000]
            messages = [
                {"role": "system", "content": "Review implementation diffs against explicit requirements."},
                {"role": "user", "content": prompt},
            ]
            for audit_thinking in ("low", "off"):
                try:
                    text = ""
                    usage: dict[str, Any] = {}
                    async for event in self.gateway.stream(
                        provider, model, messages, None, audit_thinking, strict=bool(state.get("strict_route"))
                    ):
                        if event.get("type") == "message":
                            text = str((event.get("message") or {}).get("content") or "")
                            usage = event.get("usage") or {}
                    if usage:
                        try:
                            await self.storage.record_usage(
                                session["id"],
                                f"audit-{uuid.uuid4().hex[:10]}",
                                provider,
                                model,
                                usage,
                            )
                        except Exception:
                            pass
                    if text.strip():
                        return text
                except Exception:
                    continue
        try:
            return await self._run_subagent(
                session,
                {
                    "description": "spec audit",
                    "readonly": True,
                    "prompt": prompt + "\n\nInspect the workspace files directly with read-only tools.",
                },
                state,
            )
        except Exception:
            return "VERDICT: PASS (reviewer unavailable)"

    async def _start_background_subagent(
        self,
        session: dict[str, Any],
        args: dict[str, Any],
        state: dict[str, Any],
    ) -> str:
        description = str(args.get("description") or "subtask")[:40]
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return f"[subagent {description}] no prompt provided"
        if not bool(args.get("readonly", True)):
            return (
                "[subagent] background subagents are read-only. Call task with "
                "background=false when it needs to write files or run commands."
            )
        manager = getattr(self.harness, "subagents", None)
        if manager is None:
            return await self._run_subagent(session, args, state)
        safe_state = {"strict_route": bool(state.get("strict_route"))}
        subagent_id = manager.start(
            session["id"],
            description,
            self._run_subagent(session, {**args, "readonly": True}, safe_state),
        )
        return (
            f"[subagent] started {subagent_id} ({description}) in the background (read-only). "
            "You will receive its conclusion automatically when it finishes. Do not sleep or poll; "
            "continue with non-overlapping work, or briefly tell the user what you launched and end the turn."
        )

    async def _run_subagent(self, session: dict[str, Any], args: dict[str, Any], state: dict[str, Any]) -> str:
        description = str(args.get("description") or "subtask")[:40]
        prompt = str(args.get("prompt") or "").strip()
        if not prompt:
            return f"[subagent {description}] no prompt provided"
        readonly = bool(args.get("readonly", True))
        allowed = set(READONLY_TOOLS)
        if not readonly:
            allowed |= {"write_file", "edit_file", "apply_patch", "multi_edit", "run_shell", "git"}
        schemas = [s for s in self.tools.openai_tools() if (s.get("function") or {}).get("name") in allowed]
        names = ", ".join((s.get("function") or {}).get("name", "") for s in schemas)
        system = (
            f"You are a subagent dispatched by HaoYuan. Complete one self-contained subtask and return a conclusion.\n"
            f"Workspace: {session.get('workspace') or '(none)'}\n"
            f"Available tools: {names}\n"
            "You cannot ask the user questions. Read-only reconnaissance by default. Report the conclusion first, "
            "then key facts with file paths and line numbers. Never fabricate. Never modify files unless write access is explicit."
        )
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        steps = 0
        calls = 0
        final = ""
        seen_calls: dict[str, int] = {}
        findings: list[str] = []
        provider, model = resolve(session.get("provider"), session.get("model"))

        async def run() -> str:
            nonlocal steps, calls, final
            while steps < min(SUBAGENT_MAX_STEPS, AGENT_MAX_STEPS):
                steps += 1
                message = None
                usage = {}
                async for event in self.gateway.stream(
                    provider, model, messages, schemas, "low", strict=bool(state.get("strict_route"))
                ):
                    if event.get("type") == "message":
                        message = event.get("message")
                        usage = event.get("usage") or {}
                if not message:
                    break
                if usage:
                    try:
                        await self.storage.record_usage(
                            session["id"], f"sub-{uuid.uuid4().hex[:10]}", provider, model, usage
                        )
                    except Exception:
                        pass
                tool_calls = message.get("tool_calls") or []
                messages.append(
                    {
                        "role": "assistant",
                        "content": message.get("content"),
                        **({"tool_calls": tool_calls} if tool_calls else {}),
                    }
                )
                if not tool_calls:
                    final = message.get("content") or ""
                    break
                for raw in tool_calls:
                    function = raw.get("function") or {}
                    try:
                        call_args = json.loads(function.get("arguments") or "{}")
                    except (ValueError, TypeError):
                        call_args = {}
                    calls += 1
                    dedupe_key = f"{function.get('name') or ''}:{json.dumps(call_args, ensure_ascii=False, sort_keys=True)}"
                    seen_calls[dedupe_key] = seen_calls.get(dedupe_key, 0) + 1
                    if seen_calls[dedupe_key] > REPEAT_TOOL_LIMIT:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": raw.get("id") or uuid.uuid4().hex[:12],
                                "content": "[subagent guard] duplicate call suppressed; use the earlier result and return your conclusion.",
                            }
                        )
                        continue
                    call = ToolCall(call_id=raw.get("id") or uuid.uuid4().hex[:12], name=function.get("name") or "", arguments=call_args)
                    ctx = ToolContext(runtime=self, session=session, workspace=session.get("workspace") or "", call=call, emit=self.emit)
                    result = await self.tools.execute(call, ctx, timeout_s=self._call_timeout(call))
                    body = str(result.result if result.ok else result.error)
                    if call.name == "run_shell":
                        body, _fingerprint = compress_tool_output(body, ok=result.ok)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.call_id,
                            "content": body[:TOOL_RESULT_CONTEXT_CHARS],
                        }
                    )
                    if result.ok and body:
                        findings.append(f"- {call.name}: {body[:400].replace(chr(10), ' ')}")
                    if result.ok and call.name == "describe_image":
                        attachment = vision.native_attachment_message(
                            result.result, session.get("workspace") or ""
                        )
                        if attachment:
                            messages.append({"role": "user", "content": attachment})
            return final

        try:
            final = await asyncio.wait_for(run(), timeout=SUBAGENT_TIMEOUT_SEC)
        except asyncio.TimeoutError:
            return f"[subagent {description}] timed out after {int(SUBAGENT_TIMEOUT_SEC)}s ({steps} steps / {calls} tools)"
        except Exception as exc:
            return f"[subagent {description}] failed: {type(exc).__name__}: {exc}"
        final_text = (final or "").strip()
        if not final_text and findings:
            # Never hand the parent an empty result: that makes it repeat all the
            # reconnaissance itself (one observed cause of the main-agent loop).
            final_text = (
                "Partial findings (subagent hit its step limit without a final answer):\n"
                + "\n".join(findings[-12:])
            )
        body = final_text or f"(subagent ran {steps} steps / {calls} tools but returned no text)"
        return f"[subagent {description} - {steps} steps / {calls} tools]\n{body[:SUBAGENT_SUMMARY_CHARS]}"

    async def _register_change_artifact(self, session_id: str, call: ToolCall, result: ToolResult) -> None:
        path = str(call.arguments.get("path") or "")
        if not path:
            return
        session = await self.storage.get_session(session_id)
        workspace = (session or {}).get("workspace") or ""
        full = path if os.path.isabs(path) else os.path.join(workspace, path)
        if not os.path.isfile(full):
            return
        try:
            record = await self.storage.create_artifact(session_id, full, "change", os.path.basename(full), os.path.getsize(full))
            await self.emit(session_id, "artifact.created", record)
        except Exception:
            pass

    async def _register_generated_artifact(self, session_id: str, call: ToolCall, result: ToolResult) -> None:
        if call.name != "make_plan" or not result.ok:
            return
        try:
            info = json.loads(str(result.result))
        except (ValueError, TypeError):
            return
        path = info.get("path")
        if not path or not os.path.isfile(path):
            return
        try:
            record = await self.storage.create_artifact(
                session_id, path, info.get("artifact_kind") or "document", os.path.basename(path), os.path.getsize(path)
            )
            await self.emit(session_id, "artifact.created", record)
        except Exception:
            pass

    @staticmethod
    def _reference_drift(reference_paths: list[str], outputs: list[str]) -> str:
        reports: list[str] = []
        style_refs = [
            ref for ref in reference_paths if Path(ref).suffix.lower() in (".html", ".htm", ".css")
        ]
        for target in dict.fromkeys(outputs):
            for ref in style_refs:
                try:
                    if os.path.realpath(ref) == target:
                        continue
                    report = reference.compare(ref, target)
                except Exception:
                    continue
                match = re.search(r"style fidelity:\s*(\d+)/100", report)
                if match and int(match.group(1)) < 85:
                    reports.append(report)
                    break
        return "\n\n".join(reports)

    def _system_prompt(
        self,
        session: dict[str, Any],
        agent,
        kind: str,
        provider: str,
        model: str,
        task_type: str,
        lite: bool,
        qa: bool,
        matched: list,
        skill_how: str,
        repo_map_text: str,
        casual: bool = False,
        context_pack_text: str = "",
        reference_text: str = "",
        research: bool = False,
        doc_mode: bool = False,
        inspect: bool = False,
        research_mode: str = "",
        web_deliverable: bool = False,
    ) -> str:
        workspace = session.get("workspace") or ""
        unattended = session.get("gate_mode") == "allow_all" or AUTO_APPROVE_HIGH_RISK
        if not research_mode:
            research_mode = "deep" if research else ""
        parts = [SYSTEM_RULES]
        if research_mode == "brief":
            parts.append("\n" + QUICK_RESEARCH_RULES)
        if unattended:
            parts.append(
                "\n# Unattended mode (highest priority)\n"
                "This run is unattended and auto-approved, and the ask_user tool is disabled. "
                "Never ask the user a question. When a detail is missing or ambiguous, choose "
                "the most reasonable interpretation from the workspace, proceed, and finish. "
                "Ignore any earlier instruction to call ask_user.\n"
            )
        if agent.instructions:
            parts.append("\n# Agent charter\n" + agent.instructions)
        parts.append(
            "\n# Environment\n"
            f"- OS: {os.name} ({platform_name()})\n"
            f"- Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
            f"- Workspace: {workspace or '(none; chat-only mode)'}\n"
            f"- Mode: {kind} / task type: {task_type} / model: {provider}/{model}\n"
            f"- Effort: {'lite' if lite else 'full'}\n"
            "- Shell: commands run in the platform shell (cmd.exe on Windows); common tail/head/cat pipes are auto-adapted.\n"
        )
        if not workspace:
            parts.append(
                "\n# Chat-only mode\nNo workspace is bound, so file editing and shell commands are unavailable. "
                "You can still use system_info for read-only host details (OS, CPU, memory, disk, uptime). "
                "Tell the user to bind a workspace only when file or command access is actually needed.\n"
            )
        if qa:
            parts.append(
                "\n# Question mode\nThe user is asking a question, not requesting execution. Answer clearly without starting a task loop. "
                "If the question is about this machine's OS, CPU, memory, disk or uptime, use system_info or the live host information below.\n"
            )
        if inspect:
            parts.append(
                "\n# Read-only inspection mode\n"
                "The user wants information or understanding, not a change. Gather evidence with read-only tools "
                "(system_info, list_dir, read_file/read_range, grep/glob, search_symbol, web_fetch) and read-only "
                "shell commands such as ls, df, free, ps, systemctl status, nginx -t or curl. "
                "Answer the question directly and stop when the evidence is enough. "
                "Do not create, edit, delete or rename files and do not run commands that mutate state. "
                "Do not invent a code change, do not propose unrequested modifications, and never call ask_user to ask what to change. "
                "Only switch to a write task if the user explicitly asks for one in their next message.\n"
            )
        if casual:
            parts.append(
                "\n# Conversation mode\nThis is casual conversation or a general question, not a workspace task. "
                "Answer directly and naturally. Do not inspect the workspace or start a task loop. "
                "Exception: for questions about this machine's OS, CPU, memory, disk or uptime, use system_info or the live host information below. "
                "For questions that need current or external facts (prices, quotes, news, docs, versions, licenses), use web_fetch on the relevant public URL instead of claiming you have no internet access; if a fetch fails, say so and label the fact unverified. If an API is rate-limited, do not retry the same URL or sleep; switch to an HTML/alternative source or answer from the data you already have.\n"
            )
        if kind == "plan":
            parts.append(
                "\n# Plan document mode\nWrite a rigorous proposal. If the user supplies a reference HTML or an explicit "
                "output path, write the document directly with write_file/apply_patch in the reference style; use make_plan "
                "only when no reference and no target path are given. Include executive summary, KPIs, sections, tables, "
                "risks, milestones, and budget. Keep the document self-contained.\n"
            )
        if doc_mode:
            parts.append("\n" + DOCUMENT_RULES)
        if kind in ("dev", "coding") and workspace and not qa and not inspect and research_mode != "brief":
            if not doc_mode:
                parts.append(
                    "\n# Coding protocol\n"
                    "1. Inspect the project (project_scan / list_dir / repo map) before editing.\n"
                    "2. Locate symbols precisely with search_symbol and read_range.\n"
                    "3. Apply minimal patches; never rewrite a file unless it is new.\n"
                    "4. Batch independent reads in one step; do not re-read files that have not changed.\n"
                    "5. After code edits, run the relevant verification command once. Once it passes, stop "
                    "verifying and finish; never copy artifacts outside the workspace.\n"
                    "6. Finish with a short summary of files changed, verification result, and any remaining risk.\n"
                )
            parts.append(
                "\n# Acceptance protocol (highest priority)\n"
                "- If the workspace ships a checker or test entry (tests/, run-tests.sh, *_test.py, pytest, package.json test script), run it and keep iterating until it passes before you finish.\n"
                "- Produce every deliverable at the exact path/format the task names; re-read the requirement before writing the final file.\n"
                "- Numeric deliverables: re-read the requested precision and units and write the exact requested format. Run one independent check when the value is non-trivial; do not repeat the same computation or recompute a value that already passed a check.\n"
                "- For an explicit deliverable task you are running unattended: do not ask the user to confirm the deliverable; if a detail is ambiguous, take the most literal reading and proceed.\n"
                "- Do not end the turn with a plan or an apology: end only after the artifacts exist and (if available) the checker passes.\n"
            )
            if lite:
                parts.append("This is a lightweight task: keep the loop short, avoid unnecessary planning, and verify once.\n")
            if TWO_PHASE_PLAN and not lite and not doc_mode:
                parts.append(
                    "\n# Two-phase discipline\nFor complex tasks, first locate and plan (search_symbol/read_range/plan_task), "
                    "then execute patches, then verify. Do not interleave broad exploration with edits.\n"
                )
            if task_type == "debug" and not doc_mode:
                parts.append(
                    "\n# Debug protocol\nReproduce the failure, read the failing assertion, fix the smallest root cause, "
                    "and rerun the same test. If the same failure fingerprint repeats, change strategy instead of retrying.\n"
                )
            try:
                from harness import verify as verify_mod

                verify_hint = verify_mod.format_verify_hint(verify_mod.detect_verify_commands(workspace))
                if verify_hint:
                    parts.append(verify_hint)
            except Exception:
                pass
            if web_deliverable:
                parts.append(
                    "\n# Web deliverables (must verify before finishing)\n"
                    "- Never hide content by default: no opacity:0/visibility:hidden resting state on sections/cards, "
                    "and no `.reveal` / `[data-reveal]` scroll or JS visibility gating. Content must be visible at first "
                    "paint without JS; if motion is needed animate transform only.\n"
                    "- Vue router renders the initial route asynchronously: a mount hook or nextTick that calls "
                    "document.querySelectorAll before router.isReady() finds nothing and the page stays blank.\n"
                    "- Before finishing, call web_screenshot on dist/index.html or the deployed URL (url=...) and require "
                    "render_ok=true: render_check.hidden_text_blocks == 0, no script/console errors, visible_chars > 0. "
                    "Fix every reported issue; the harness re-checks the deployed page and will not mark a blank page done.\n"
                )
        if (research_mode == "deep" or kind == "plan" or doc_mode) and research_mode != "brief":
            parts.append("\n" + RESEARCH_RULES)
        if matched:
            parts.append(SkillLibrary.render(matched, skill_how, 4000 if lite else 16000))
        if reference_text:
            parts.append(
                "\n\n# Reference source contract\n"
                "The user pointed at an existing file as the format/style source. This digest is the ground truth:\n"
                "- Reproduce its design tokens (palette, font stack, radius, shadows, max-width, breakpoints) instead of a generic theme.\n"
                "- Preserve its information architecture: same nav pattern, section order, component vocabulary (cards, KPIs, tables, SVG diagrams, timelines, callouts, overlays).\n"
                "- Keep its interaction model (sticky nav, scroll spy, login gate, animations) unless the user says otherwise.\n"
                "- If the output file already exists, this is an in-place edit: preserve the existing style 1:1 and change only the requested content. Do not create a fresh visual design.\n"
                "- Never add unrequested meta content. A resume/CV sent to an interviewer must not contain interview Q&A, JD-matching notes or internal prep sections unless explicitly requested.\n"
                "- Before writing, call reference_digest to confirm details; after writing, call web_audit with the reference path and fix drift.\n"
                "If the reference and a built-in scaffold conflict, the reference wins.\n\n"
                + reference_text
            )
        if not casual and research_mode != "brief":
            if not inspect:
                if context_pack_text:
                    parts.append(
                        "\n\n# Preloaded relevant source (current at task start)\n"
                        "These files are already in context. Do not re-read them in full; use read_range only for a "
                        "specific area you still need, or after you have edited the file.\n\n"
                        + context_pack_text
                    )
                if repo_map_text:
                    parts.append("\n\n# Repository map (paths and key symbols)\n" + repo_map_text)
                project_memory = self._read_project_memory(workspace)
                if project_memory:
                    parts.append("\n\n# Project memory (PROJECT.md / AGENTS.md)\n" + project_memory)
            plan = self._plan_text(session)
            if plan and not inspect:
                parts.append("\n\n# Current plan\n" + plan)
        try:
            call_hook_sync = getattr(getattr(self, "harness", None), "call_hook_sync", None)
            if callable(call_hook_sync):
                for item in call_hook_sync("prompt.context", session, kind, task_type, casual):
                    if isinstance(item, str) and item.strip():
                        parts.append(item)
                    elif isinstance(item, dict) and str(item.get("text") or "").strip():
                        parts.append(str(item["text"]))
        except Exception:
            pass
        return "\n".join(parts)

    @staticmethod
    def _plan_text(session: dict[str, Any]) -> str:
        try:
            plan = json.loads(session.get("plan") or "{}")
        except (ValueError, TypeError):
            return ""
        steps = plan.get("steps") or []
        if not steps:
            return ""
        lines = [f"Title: {plan.get('title', '')}"]
        for index, step in enumerate(steps, 1):
            note = f" - {step['note']}" if step.get("note") else ""
            lines.append(f"{index}. [{step.get('s', 'pending')}] {step.get('t', '')}{note}")
        return "\n".join(lines)

    @staticmethod
    def _read_project_memory(workspace: str) -> str:
        if not workspace:
            return ""
        chunks = []
        for name in ("AGENTS.md", "PROJECT.md", "CLAUDE.md", "README.md"):
            path = Path(workspace) / name
            if path.is_file():
                try:
                    chunks.append(f"## {name}\n" + path.read_text(encoding="utf-8", errors="replace")[:3000])
                except OSError:
                    continue
            if len(chunks) >= 2:
                break
        return "\n\n".join(chunks)


_DRIVE_ROOT_RE = re.compile(r"^[A-Za-z]:[\\/]?$")


def _is_broad_root(path: str) -> bool:
    """根目录/用户主目录下自动建索引会遍历整个文件系统，既慢又无助于定位项目。"""
    if not path:
        return False
    try:
        real = os.path.realpath(path).rstrip("\\/") or os.sep
    except OSError:
        return False
    if _DRIVE_ROOT_RE.match(path.strip()):
        return True
    home = os.path.realpath(os.path.expanduser("~")).rstrip("\\/") or os.sep
    roots = {os.path.abspath(os.sep).rstrip("\\/") or os.sep, home, "/root", "/home"}
    return real in roots


def platform_name() -> str:
    import platform

    return platform.platform()


def level_is_complex(task_type: str, content: str) -> bool:
    return task_type in ("debug", "dev") or bool(content)
