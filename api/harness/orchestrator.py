from __future__ import annotations

import json
import os
import re
import subprocess
import uuid
from datetime import datetime
from typing import Any

from configs.configs import (
    ORCH_BLACKBOARD_FILE,
    ORCH_BRANCH_PREFIX,
    ORCH_CONTRACT_FILE,
    ORCH_ISOLATION,
    ORCH_MAX_PARALLEL,
    ORCH_MAX_TASKS,
    ORCH_PORT_BASE,
    ORCH_PORT_STRIDE,
    ORCH_WORKTREE_DIR,
)
from configs.models import resolve


def _run(repo: str, args: list[str], timeout: int = 60) -> tuple[int, str, str]:
    try:
        process = subprocess.run(args, cwd=repo, capture_output=True, text=True, timeout=timeout)
        return process.returncode, process.stdout, process.stderr
    except Exception as exc:
        return 1, "", str(exc)


def ensure_repo(workspace: str) -> tuple[bool, str]:
    code, out, _ = _run(workspace, ["git", "rev-parse", "--is-inside-work-tree"])
    if code != 0 or "true" not in out:
        return False, "workspace is not a git repository"
    code, out, _ = _run(workspace, ["git", "rev-parse", "HEAD"])
    if code != 0:
        return False, "repository has no commits; create an initial commit first"
    return True, "ok"


def current_branch(repo: str) -> str:
    code, out, _ = _run(repo, ["git", "rev-parse", "--abbrev-ref", "HEAD"])
    return out.strip() if code == 0 else ""


def create_worktree(repo: str, task_id: str, base_branch: str) -> tuple[bool, str, str, str]:
    path = os.path.join(repo, ORCH_WORKTREE_DIR, task_id)
    branch = f"{ORCH_BRANCH_PREFIX}{task_id}"
    if os.path.isdir(path):
        return True, path, branch, "reused"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    code, _, err = _run(repo, ["git", "worktree", "add", "-b", branch, path, base_branch], timeout=120)
    if code != 0:
        return False, "", "", err[:500]
    return True, path, branch, "created"


def merge_branch(repo: str, task_id: str, message: str) -> tuple[bool, str]:
    branch = f"{ORCH_BRANCH_PREFIX}{task_id}"
    code, _, err = _run(repo, ["git", "merge", "--no-ff", branch, "-m", message], timeout=180)
    if code == 0:
        return True, "merged"
    # Conflict governance: do not drop the whole worker branch. Abort and retry
    # preferring the incoming branch for conflicting hunks while still merging
    # non-overlapping work from both sides; then the mandatory build/verify gate
    # catches any real breakage. Record that resolution happened.
    _run(repo, ["git", "merge", "--abort"])
    code2, _, err2 = _run(
        repo, ["git", "merge", "--no-ff", "-X", "theirs", branch, "-m", message], timeout=180
    )
    if code2 == 0:
        return True, "merged (auto-resolved conflicts, incoming preferred)"
    _run(repo, ["git", "merge", "--abort"])
    return False, (err or err2)[:800]


def commit_worktree(worktree: str, message: str) -> bool:
    """Commit uncommitted worker changes so merge_all actually sees them.

    Workers write files in their isolated git worktree but are not guaranteed to
    run `git commit` themselves. Without this, the task branch has no new commits
    and `git merge` silently drops all worker output (observed in a smoke test:
    the file existed only under .haoyuan/wt/<task>/). Commit in the worktree so
    the branch carries the work, then the normal --no-ff merge can pick it up.
    """
    if not worktree or not os.path.isdir(worktree):
        return False
    _run(worktree, ["git", "add", "-A"], timeout=120)
    code, out, err = _run(
        worktree,
        [
            "git", "-c", "user.email=orchestrator@haoyuan.local",
            "-c", "user.name=HaoYuan Orchestrator",
            "commit", "-m", (message or "worker changes")[:200],
        ],
        timeout=120,
    )
    if code == 0:
        return True
    # "nothing to commit" is a success (already committed by the worker).
    text = (out or "") + (err or "")
    return "nothing to commit" in text or "working tree clean" in text



class PortAllocator:
    def __init__(self, base: int = ORCH_PORT_BASE, stride: int = ORCH_PORT_STRIDE):
        self.base = base
        self.stride = stride
        self.index = 0

    def allocate(self, task_id: str) -> list[int]:
        start = self.base + self.index * self.stride
        self.index += 1
        return list(range(start, start + self.stride))


async def decompose(harness, goal: str, provider: str, model: str) -> tuple[list[dict[str, Any]], str]:
    prompt = (
        "Break the goal below into 2-6 independent engineering tasks for parallel AI workers. "
        "If the deliverable is a multi-page site or multi-section document, let each task own distinct "
        "files/sections and add one integration/verification task that merges, builds and checks the result; "
        "never let two tasks write the same file. "
        "Return ONLY a JSON array. Each item: {\"id\":\"t1\",\"role\":\"backend|frontend|test|docs\","
        "\"title\":\"...\",\"instruction\":\"self-contained instruction with acceptance criteria\","
        "\"depends_on\":[\"t0\"]}. Keep dependencies minimal.\n\nGoal:\n" + goal
    )
    try:
        text = await harness.gateway.complete_text(
            provider,
            model,
            [
                {"role": "system", "content": "You are a technical lead who decomposes work into parallel tasks."},
                {"role": "user", "content": prompt},
            ],
            thinking="off",
        )
        start = text.find("[")
        end = text.rfind("]")
        if start >= 0 and end > start:
            data = json.loads(text[start : end + 1])
            tasks = []
            for index, item in enumerate(data[:ORCH_MAX_TASKS], 1):
                tasks.append(
                    {
                        "id": str(item.get("id") or f"t{index}"),
                        "role": str(item.get("role") or "backend"),
                        "title": str(item.get("title") or f"Task {index}"),
                        "instruction": str(item.get("instruction") or ""),
                        "depends_on": list(item.get("depends_on") or []),
                    }
                )
            if tasks:
                return tasks, "llm"
    except Exception:
        pass
    return (
        [
            {
                "id": "t1",
                "role": "backend",
                "title": "Backend implementation",
                "instruction": f"Implement the backend portion of the goal.\n\nGoal:\n{goal}\n\nAdd tests where practical.",
                "depends_on": [],
            },
            {
                "id": "t2",
                "role": "frontend",
                "title": "Frontend implementation",
                "instruction": f"Implement the frontend portion of the goal.\n\nGoal:\n{goal}\n\nFollow the shared contract and verify the build.",
                "depends_on": [],
            },
            {
                "id": "t3",
                "role": "test",
                "title": "Integration verification",
                "instruction": f"Verify the integrated implementation against the goal, run the test suite, and fix integration issues.\n\nGoal:\n{goal}",
                "depends_on": ["t1", "t2"],
            },
        ],
        "heuristic",
    )


PLAN_TASK_LIMIT = max(2, min(ORCH_MAX_TASKS, 6))

PLAN_PROMPT = """You are the lead of an AI engineering team. Decide how the user's request should be executed.

Return ONLY a JSON object, with no markdown fences and no prose:
- Single agent:
  {"mode":"single","reason":"one short sentence"}
- Multi agent:
  {"mode":"multi","reason":"one short sentence","tasks":[
    {"id":"t1","role":"backend|frontend|test|docs|research|writer|reviewer|general","title":"...","instruction":"self-contained instruction with acceptance criteria","depends_on":[]}
  ]}

Decision rules:
- Choose "single" for greetings, chit-chat, simple questions, explanations, translations, single-file edits, or any request one agent can finish coherently.
- Choose "multi" ONLY when the work has clearly separable parts that genuinely benefit from parallel specialists (for example backend + frontend + tests, or research + writing + review).
- For "multi", choose the minimum number of tasks that adds real parallelism (normally 2-4, hard maximum {max_tasks}). Each task must be self-contained, non-overlapping, and include acceptance criteria. Keep dependencies minimal.
- Never create two tasks that research the same sources or produce the same artifact. Consolidate research into one task.
- For a multi-page site or multi-section document, split independent pages/sections into parallel tasks that each own distinct files, and make exactly one task responsible for integration (merge, build, HTTP checks, per-section screenshots). No two tasks may write the same file.
- Only the task that actually produces the final artifact should mention its output path. Research/reviewer tasks must return findings or a review as text and must not be assigned the final deliverable file.
- If the work is mostly sequential, tightly coupled, or coordination overhead would make it slower than one agent, choose "single".
- Never invent unrelated work. If unsure, choose "single".
- Write "reason", "title" and "instruction" in the same language as the user request.

User request:
{goal}"""


def _extract_json_object(text: str) -> Any:
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except Exception:
        return None


def _safe_task_id(value: Any) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", str(value or "")).strip("-_")
    return cleaned or "task"


def _normalize_plan_tasks(raw: Any, limit: int = PLAN_TASK_LIMIT) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    raw_ids = [
        str(item.get("id") or f"t{index + 1}") if isinstance(item, dict) else f"t{index + 1}"
        for index, item in enumerate(raw)
    ]
    used: set[str] = set()
    safe_ids: list[str] = []
    id_map: dict[str, str] = {}
    for index, raw_id in enumerate(raw_ids):
        base = _safe_task_id(raw_id) or f"t{index + 1}"
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}-{suffix}"
            suffix += 1
        used.add(candidate)
        safe_ids.append(candidate)
        id_map[raw_id] = candidate
    tasks: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        instruction = str(item.get("instruction") or "").strip()
        if not instruction:
            continue
        raw_id = raw_ids[index]
        task_id = safe_ids[index]
        depends_on = []
        for dep in item.get("depends_on") or []:
            mapped = id_map.get(str(dep))
            if mapped and mapped != task_id and mapped not in depends_on:
                depends_on.append(mapped)
        tasks.append(
            {
                "id": task_id,
                "role": str(item.get("role") or "general").strip()[:40] or "general",
                "title": str(item.get("title") or f"Task {index + 1}").strip()[:120] or f"Task {index + 1}",
                "instruction": instruction,
                "depends_on": depends_on,
            }
        )
        if len(tasks) >= limit:
            break
    return tasks


_CODING_ROLES = {"backend", "frontend", "test", "dev", "coding", "reviewer", "fix", "qa"}
_READ_ROLES = {"research", "writer", "docs", "general", "analyst"}


def _map_role_to_member(role: str, members: list[str], index: int) -> str:
    """把计划里的角色映射到团队名册，优先保留能干活的能力而不是按位置轮流。

    例如名册是 ``[general, coding]`` 时，backend/frontend/test 应落到 ``coding``，
    而不是被轮流塞给只读的 ``general``，否则团队会一直「有任务但改不了文件」。
    """
    role = (role or "").strip()
    lowered = role.lower()
    if role in members:
        return role
    if lowered in _CODING_ROLES:
        for candidate in members:
            if candidate.lower() in ("coding", "dev", "developer"):
                return candidate
    if lowered in _READ_ROLES:
        for candidate in members:
            if candidate.lower() == "general":
                return candidate
    return members[index % len(members)]


async def plan_agents(
    harness, goal: str, provider: str = "", model: str = "",
    members: list[str] | None = None, lead: str = "",
) -> dict[str, Any]:
    """Let the model decide between a single agent and a model-authored multi-agent plan.

    传入 ``members`` 时表示"团队名册约束"：任务的执行角色必须取自该名册，团长 ``lead`` 负责整合。
    """
    goal = (goal or "").strip()
    provider, model = resolve(provider, model)
    members = [str(m).strip() for m in (members or []) if str(m).strip()]
    if not goal:
        return {"mode": "single", "reason": "empty_request", "source": "fallback", "provider": provider, "model": model}
    prompt = PLAN_PROMPT.replace("{max_tasks}", str(PLAN_TASK_LIMIT)).replace("{goal}", goal)
    if members:
        note = (
            "\n\n可用团队名册：" + ", ".join(members) + "。"
            "如果你判断需要多 Agent 协作，每个任务的 role 应取自该名册；"
            "如果你判断单 Agent 就能完成（问候、闲聊、简单问答、单文件修改等），仍然返回 single，不要为了用团队而硬拆任务；"
            "返回 single 时请额外给出 role 字段，取值为名册中最适合单独完成该任务的角色。"
        )
        if lead:
            note += f"团队团长为 {lead}，负责整合与最终交付。"
        prompt += note
    try:
        text = await harness.gateway.complete_text(
            provider,
            model,
            [
                {"role": "system", "content": "You are a technical lead who decides between one agent and a multi-agent team."},
                {"role": "user", "content": prompt},
            ],
            thinking="off",
        )
        data = _extract_json_object(text)
        if not isinstance(data, dict):
            raise ValueError("planner returned no JSON object")
        mode = str(data.get("mode") or "").strip().lower()
        reason = str(data.get("reason") or "").strip()[:240]
        tasks = _normalize_plan_tasks(data.get("tasks"))
        if members:
            for index, task in enumerate(tasks):
                task["role"] = _map_role_to_member(task["role"], members, index)
        if mode == "multi" and len(tasks) >= 2:
            return {
                "mode": "multi",
                "reason": reason or "separable work benefits from parallel specialists",
                "source": "llm",
                "tasks": tasks,
                "provider": provider,
                "model": model,
            }
        return {
            "mode": "single",
            "reason": reason or "one agent can complete this request",
            "source": "llm",
            "provider": provider,
            "model": model,
            **(
                {"role": _map_role_to_member(str(data.get("role") or "").strip(), members, 0)}
                if members
                else {}
            ),
        }
    except Exception as exc:
        return {
            "mode": "single",
            "reason": "planner_unavailable",
            "detail": str(exc)[:240],
            "source": "fallback",
            "provider": provider,
            "model": model,
        }


def _write_contract(repo: str, goal: str, tasks: list[dict[str, Any]]) -> str:
    lines = ["# Contract", "", f"Goal: {goal}", "", "## Responsibilities"]
    for task in tasks:
        lines.append(f"- `{task['id']}` ({task['role']}): {task['title']}")
    lines += ["", "## Rules", "- Respect existing interfaces; keep changes backward compatible.", "- Record decisions in the blackboard."]
    text = "\n".join(lines) + "\n"
    path = os.path.join(repo, ORCH_CONTRACT_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def _write_blackboard(repo: str, goal: str, branch: str) -> None:
    path = os.path.join(repo, ORCH_BLACKBOARD_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"# Blackboard\n\nGoal: {goal}\nBase branch: {branch}\n\n")


def append_blackboard(repo: str, line: str) -> None:
    path = os.path.join(repo, ORCH_BLACKBOARD_FILE)
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"- [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {line}\n")
    except OSError:
        pass


def _clip_text(text: Any, limit: int) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit].rstrip() + "\n…"


async def _origin_markers(harness, session_id: str) -> dict[str, str]:
    try:
        rows = await harness.storage._fetch(
            "SELECT DISTINCT tool_name, role FROM messages WHERE session_id=? AND tool_name LIKE 'orch-%'",
            (session_id,),
        )
    except Exception:
        rows = []
    return {
        str(row.get("tool_name")): str(row.get("role") or "")
        for row in rows
        if row.get("tool_name")
    }


async def _emit_origin_message(harness, session_id: str, role: str, content: str, marker: str = "") -> None:
    if not session_id or not content:
        return
    row = await harness.storage.add_message(session_id, "", role, content, tool_name=marker)
    await harness.events.emit(
        session_id,
        "message.saved",
        {"msg_id": (row or {}).get("id"), "role": role, "content": content, "source": "orchestrator"},
    )


def _format_team_start(tasks: list[dict[str, Any]]) -> str:
    lines = ["**多 Agent 已启动**", "", f"共 {len(tasks)} 位 AI 员工："]
    for task in tasks:
        lines.append(f"- `{task.get('role') or 'worker'}` · {task.get('title') or '任务'}")
    lines += ["", "员工会话在后台自动执行，工具调用无需逐个审批。", "执行过程可在「多 Agent」面板中实时查看。"]
    return "\n".join(lines)


def _format_team_summary(orch: dict[str, Any], tasks: list[dict[str, Any]]) -> str:
    done = sum(1 for task in tasks if task.get("status") == "done")
    label = "已完成" if orch.get("status") == "done" else "执行失败"
    lines = [f"**多 Agent 执行结果 · {label}**", "", f"完成 {done}/{len(tasks)} 位员工，目标：{orch.get('goal') or ''}", ""]
    for index, task in enumerate(tasks, 1):
        lines.append(f"**{index}. {task.get('role') or 'worker'} · {task.get('title') or '任务'}（{task.get('status') or ''}）**")
        result = _clip_text(task.get("result"), 1400)
        lines.append(result or "（无输出）")
        lines.append("")
    if orch.get("error"):
        lines += ["**错误信息**", str(orch["error"])[:1200], ""]
    return "\n".join(lines)


async def _ensure_origin_context(harness, orch: dict[str, Any], include_tasks: bool = True) -> None:
    session_id = (orch or {}).get("origin_session_id") or ""
    oid = (orch or {}).get("id") or ""
    if not session_id or not oid:
        return
    tasks = orch.get("tasks") if include_tasks else []
    markers = await _origin_markers(harness, session_id)
    goal_marker = f"orch-goal:{oid}"
    start_marker = f"orch-start:{oid}"
    summary_marker = f"orch-summary:{oid}"
    if goal_marker not in markers and orch.get("goal"):
        await _emit_origin_message(harness, session_id, "user", str(orch.get("goal")), goal_marker)
    migrated_notice = False
    for notice_marker in (start_marker, summary_marker):
        role = markers.get(notice_marker)
        if role and role != "system":
            await harness.storage._write(
                "UPDATE messages SET role='system' WHERE session_id=? AND tool_name=?",
                (session_id, notice_marker),
            )
            migrated_notice = True
    fix_marker = f"orch-fix:{oid}"
    if migrated_notice and fix_marker not in markers:
        await _emit_origin_message(
            harness,
            session_id,
            "system",
            "**编排说明**：多 Agent 任务由独立员工会话并行执行，主会话只接收目标和汇总结果；"
            "如果之前把「已启动」当成主会话自身动作，可以忽略那条说明。",
            fix_marker,
        )
    if tasks and start_marker not in markers:
        await _emit_origin_message(harness, session_id, "system", _format_team_start(tasks), start_marker)
    if include_tasks and tasks and orch.get("status") in ("done", "error") and summary_marker not in markers:
        await _emit_origin_message(
            harness, session_id, "system", _format_team_summary(orch, tasks), summary_marker
        )


async def _publish_origin_summary(harness, orch: dict[str, Any], tasks: list[dict[str, Any]]) -> None:
    await _ensure_origin_context(harness, {**(orch or {}), "tasks": tasks}, include_tasks=True)


async def stop_orchestration(harness, oid: str) -> dict[str, Any]:
    orch = await harness.storage.get_orchestration(oid)
    if not orch:
        raise ValueError("orchestration not found")
    if orch.get("status") in ("done", "error"):
        return {"stopped": False, "status": orch.get("status"), "reason": "already finished"}
    tasks = await harness.storage.list_orch_tasks(oid)
    stopped: list[str] = []
    for task in tasks:
        if task.get("status") in ("done", "skipped", "error"):
            continue
        session_id = task.get("session_id")
        if session_id:
            try:
                await harness.manager.cancel(session_id)
            except Exception:
                pass
            try:
                harness.manager.clear_pending(session_id)
            except Exception:
                pass
        await harness.storage.update_orch_task(task["id"], status="error", result="Stopped by user")
        await harness.events.emit(
            oid, "orchestration.task.error", {"task_id": task["id"], "stopped": True}
        )
        stopped.append(task["id"])
    tasks = await harness.storage.list_orch_tasks(oid)
    await _publish_origin_summary(
        harness, {**(orch or {}), "status": "error", "error": "stopped by user"}, tasks
    )
    await harness.storage.update_orchestration(oid, status="error", error="stopped by user")
    await harness.events.emit(oid, "orchestration.stopped", {"tasks": stopped})
    return {"stopped": True, "status": "error", "tasks": stopped}


async def append_instruction(
    harness, oid: str, instruction: str, task_ids: list[str] | None = None
) -> dict[str, Any]:
    instruction = (instruction or "").strip()
    if not instruction:
        raise ValueError("instruction is required")
    orch = await harness.storage.get_orchestration(oid)
    if not orch:
        raise ValueError("orchestration not found")
    if orch.get("status") in ("done", "error"):
        raise ValueError("orchestration already finished")
    tasks = await harness.storage.list_orch_tasks(oid)
    target_ids = {str(task_id) for task_id in (task_ids or []) if task_id}
    targets = [task for task in tasks if not target_ids or task["id"] in target_ids]
    labels = [str(task.get("title") or task["id"]) for task in targets]
    origin_content = f"[追加给 {'、'.join(labels)}] {instruction}" if target_ids and labels else instruction
    applied: list[dict[str, Any]] = []
    for task in targets:
        status = task.get("status")
        if status in ("running", "ready"):
            session_id = task.get("session_id")
            if not session_id:
                continue
            message = f"[追加要求 · 只处理与你当前职责相关的部分]\n{instruction}"
            await harness.storage.add_message(session_id, "", "user", message)
            await harness.events.emit(
                session_id,
                "message.saved",
                {"role": "user", "content": message, "source": "orchestrator.append"},
            )
            applied.append({"task_id": task["id"], "title": task.get("title"), "mode": "live"})
        elif status == "pending":
            merged = (task.get("instruction") or "") + "\n\n## 追加要求\n" + instruction
            await harness.storage.update_orch_task(task["id"], instruction=merged)
            applied.append({"task_id": task["id"], "title": task.get("title"), "mode": "queued"})
    if not applied:
        raise ValueError("no matching active or pending tasks")
    if orch.get("origin_session_id"):
        await _emit_origin_message(harness, orch["origin_session_id"], "user", origin_content)
    return {"id": oid, "instruction": instruction, "applied": applied}


async def create_orchestration(
    harness,
    goal: str,
    workspace: str,
    provider: str = "",
    model: str = "",
    tasks: list[dict[str, Any]] | None = None,
    origin_session_id: str = "",
    gate_mode: str = "",
    gate_allow: list[str] | None = None,
    doc_ids: list[str] | None = None,
) -> dict[str, Any]:
    goal = (goal or "").strip()
    if not goal:
        raise ValueError("goal is required")
    workspace = (workspace or "").strip()
    if not workspace or not os.path.isdir(workspace):
        raise ValueError(f"workspace does not exist: {workspace}")
    # Non-git workspaces are supported in shared mode: workers run in the same
    # directory (no worktree/branch isolation) instead of failing.
    git_ready, _ = ensure_repo(workspace)
    base_branch = current_branch(workspace) if git_ready else ""
    provider, model = resolve(provider, model)
    source = "manual"
    if not tasks:
        tasks, source = await decompose(harness, goal, provider, model)
    tasks = tasks[:ORCH_MAX_TASKS]
    if doc_ids:
        try:
            from extensions import knowledge

            refs = await knowledge.load_docs_for_context(doc_ids)
            doc_context = knowledge.format_explicit_docs(refs)
        except Exception:
            doc_context = ""
        if doc_context:
            for task in tasks:
                task["instruction"] = (
                    (task.get("instruction") or "")
                    + "\n\n## 用户显式引用的资料（请优先依据以下内容）\n"
                    + doc_context
                )
    contract = _write_contract(workspace, goal, tasks)
    _write_blackboard(workspace, goal, base_branch or "(non-git shared workspace)")
    orch = await harness.storage.create_orchestration(goal, workspace, contract, origin_session_id)
    oid = orch["id"]
    # Task ids are only unique inside one orchestration; the storage table uses
    # a global primary key, so namespace them per orchestration run.
    suffix = oid[-6:]
    id_map = {
        str(task.get("id") or f"t{index + 1}"): f"{str(task.get('id') or f't{index + 1}')}-{suffix}"
        for index, task in enumerate(tasks)
    }
    # Workers run headless, so interactive approvals always time out and stall
    # the team. Honour an explicit allow-list, otherwise auto-approve tools.
    worker_gate = gate_mode if gate_mode in ("allow_all", "allow_list") else "allow_all"
    worker_allow = list(gate_allow or []) if worker_gate == "allow_list" else None
    allocator = PortAllocator()
    for index, task in enumerate(tasks):
        raw_id = str(task.get("id") or f"t{index + 1}")
        task_id = id_map[raw_id]
        ports = allocator.allocate(task_id)
        worktree_path, branch = "", ""
        if ORCH_ISOLATION == "worktree" and git_ready:
            created, path, branch_name, _ = create_worktree(workspace, task_id, base_branch)
            if created:
                worktree_path, branch = path, branch_name
        worker_workspace = worktree_path or workspace
        role_name = str(task.get("role") or "")
        worker_meta = {
            "orchestration_id": oid,
            "orchestration_task": task_id,
            "orchestration_role": role_name,
        }
        # 团队名册约束：若该职责是已注册角色，则把 worker 会话绑定到该角色人设运行。
        if role_name and role_name in set(harness.agents.names()):
            worker_meta["agent"] = role_name
        session = await harness.manager.create_session(
            kind="dev",
            title=f"[{task.get('role', 'worker')}] {task.get('title', raw_id)}",
            provider=provider,
            model=model,
            workspace=worker_workspace,
            gate_mode=worker_gate,
            gate_allow=worker_allow,
            meta=worker_meta,
        )
        await harness.storage.update_session(session["id"], orch_id=oid, orch_role=str(task.get("role") or ""))
        await harness.storage.add_orch_task(
            {
                "id": task_id,
                "orch_id": oid,
                "seq": index,
                "role": task.get("role", ""),
                "title": task.get("title", raw_id),
                "instruction": task.get("instruction", ""),
                "depends_on": [id_map.get(dep, dep) for dep in (task.get("depends_on") or [])],
                "session_id": session["id"],
                "worktree": worktree_path,
                "branch": branch,
                "ports": ports,
                "status": "pending",
            }
        )
    await harness.storage.update_orchestration(oid, status="running")
    await harness.events.emit(oid, "orchestration.created", {"goal": goal, "source": source, "tasks": [t["id"] for t in tasks]})
    if origin_session_id:
        await _ensure_origin_context(
            harness,
            {"id": oid, "origin_session_id": origin_session_id, "goal": goal, "status": "running", "tasks": tasks},
            include_tasks=True,
        )
    await advance(harness, oid)
    return await get_orchestration(harness, oid)


def _attach_task_pending(harness, tasks: list[dict[str, Any]]) -> None:
    for task in tasks:
        session_id = task.get("session_id")
        if not session_id:
            continue
        try:
            task["pending"] = harness.manager.get_pending(session_id)
        except Exception:
            task["pending"] = None


# A worker session that already reached a terminal status but whose orchestration
# task is still "running" means the ``done``/``error`` sink event was missed
# (server restart, failed write, etc.). Left alone, the team card spins forever
# and the origin composer keeps appending to a dead team. Reconcile after this
# grace period so those orchestrations finish instead of looping.
STALE_TASK_SECONDS = 120


def _seconds_since(stamp: Any) -> float:
    try:
        value = datetime.strptime(str(stamp), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, (datetime.now() - value).total_seconds())


async def _reconcile_stale_tasks(harness, orch: dict[str, Any] | None) -> bool:
    if not orch or orch.get("status") not in ("running", "merging"):
        return False
    tasks = await harness.storage.list_orch_tasks(orch["id"])
    changed = False
    for task in tasks:
        if task.get("status") != "running":
            continue
        session_id = task.get("session_id")
        if not session_id or _seconds_since(task.get("updated_at")) < STALE_TASK_SECONDS:
            continue
        session = await harness.storage.get_session(session_id)
        status = str((session or {}).get("status") or "")
        if status not in ("done", "error", "cancelled", "idle"):
            continue
        new_status = "done" if status == "done" else "error"
        result = (
            "已完成（会话结束但事件丢失，已自动同步）"
            if new_status == "done"
            else f"员工会话状态为 {status or 'unknown'}，未产出结果（已自动结束以免卡住团队）"
        )
        await harness.storage.update_orch_task(task["id"], status=new_status, result=result)
        await harness.events.emit(orch["id"], "orchestration.task." + new_status, {"task_id": task["id"], "reconciled": True})
        changed = True
    if not changed:
        return False
    tasks = await harness.storage.list_orch_tasks(orch["id"])
    if tasks and all(task["status"] in ("done", "skipped", "error") for task in tasks):
        await merge_all(harness, orch["id"])
    return True


async def get_orchestration(harness, oid: str) -> dict[str, Any] | None:
    orch = await harness.storage.get_orchestration(oid)
    if not orch:
        return None
    if await _reconcile_stale_tasks(harness, orch):
        orch = await harness.storage.get_orchestration(oid) or orch
    orch["tasks"] = await harness.storage.list_orch_tasks(oid)
    _attach_task_pending(harness, orch["tasks"])
    return orch


async def list_orchestrations(
    harness, session_id: str = "", include_tasks: bool = False
) -> list[dict[str, Any]]:
    items = await harness.storage.list_orchestrations(session_id)
    for item in items:
        if await _reconcile_stale_tasks(harness, item):
            item.update(await harness.storage.get_orchestration(item["id"]) or {})
    if include_tasks:
        for item in items:
            item["tasks"] = await harness.storage.list_orch_tasks(item["id"])
            _attach_task_pending(harness, item["tasks"])
    if session_id:
        for item in items:
            await _ensure_origin_context(harness, item, include_tasks=include_tasks)
    return items


async def ready_task_ids(harness, oid: str) -> list[str]:
    tasks = await harness.storage.list_orch_tasks(oid)
    done = {task["id"] for task in tasks if task["status"] in ("done", "skipped")}
    ready = []
    for task in tasks:
        if task["status"] != "pending":
            continue
        if set(task.get("depends_on") or []) <= done:
            ready.append(task["id"])
    return ready


async def advance(harness, oid: str, dispatch: bool = True) -> dict[str, Any]:
    orch = await harness.storage.get_orchestration(oid)
    if not orch:
        return {"scheduled": [], "status": "not_found"}
    tasks = await harness.storage.list_orch_tasks(oid)
    if tasks and all(task["status"] in ("done", "skipped", "error") for task in tasks):
        merged = await merge_all(harness, oid)
        return {"scheduled": [], "status": "done" if merged else "error"}
    # A failed dependency must not leave its dependents pending forever.
    failed = {task["id"] for task in tasks if task["status"] == "error"}
    blocked = []
    for task in tasks:
        if task["status"] != "pending":
            continue
        deps = task.get("depends_on") or []
        if any(dep in failed for dep in deps):
            reason = "Blocked: dependency failed (" + ", ".join(dep for dep in deps if dep in failed) + ")"
            await harness.storage.update_orch_task(task["id"], status="error", result=reason)
            await harness.events.emit(oid, "orchestration.task.error", {"task_id": task["id"], "blocked": True})
            blocked.append(task["id"])
    if blocked:
        tasks = await harness.storage.list_orch_tasks(oid)
        if all(task["status"] in ("done", "skipped", "error") for task in tasks):
            merged = await merge_all(harness, oid)
            return {"scheduled": [], "status": "done" if merged else "error", "blocked": blocked}
    running = sum(1 for task in tasks if task["status"] in ("running", "ready"))
    capacity = max(0, ORCH_MAX_PARALLEL - running)
    ready = await ready_task_ids(harness, oid)
    scheduled = ready[:capacity]
    for task_id in scheduled:
        await harness.storage.update_orch_task(task_id, status="ready")
        if dispatch:
            await _dispatch(harness, oid, task_id)
    return {"scheduled": scheduled, "status": "running"}


async def _dispatch(harness, oid: str, task_id: str) -> None:
    tasks = await harness.storage.list_orch_tasks(oid)
    task = next((item for item in tasks if item["id"] == task_id), None)
    if not task or not task.get("session_id"):
        return
    await harness.storage.update_orch_task(task_id, status="running")
    header = (
        f"[Orchestration {oid} | task {task_id} | role {task['role']}]\n"
        f"Isolated workspace: {task.get('worktree') or '(shared)'}\n"
        f"Suggested ports: {task.get('ports')}\n"
        f"Contract: {ORCH_CONTRACT_FILE}; blackboard: {ORCH_BLACKBOARD_FILE}\n\n"
    )
    await harness.storage.add_message(
        task["session_id"], "", "user", header + (task.get("instruction") or "")
    )
    await harness.events.emit(
        task["session_id"],
        "message.saved",
        {"role": "user", "content": header + (task.get("instruction") or ""), "source": "orchestrator"},
    )
    await harness.events.emit(oid, "orchestration.task.started", {"task_id": task_id, "role": task["role"]})
    harness.manager.enqueue(task["session_id"])


async def mark_task(harness, oid: str, task_id: str, status: str, result: str = "") -> None:
    await harness.storage.update_orch_task(task_id, status=status, result=(result or "")[:4000])
    await harness.events.emit(oid, "orchestration.task." + status, {"task_id": task_id})
    await advance(harness, oid)


async def merge_all(harness, oid: str) -> bool:
    orch = await harness.storage.get_orchestration(oid)
    if not orch:
        return False
    if orch.get("status") in ("done", "error"):
        return orch.get("status") == "done"
    await harness.storage.update_orchestration(oid, status="merging")
    tasks = await harness.storage.list_orch_tasks(oid)
    conflicts = []
    resolved = []
    for task in tasks:
        if task["role"] == "chief" or not task.get("branch") or task["status"] != "done":
            continue
        # Persist the worker's work onto its branch before merging, otherwise the
        # branch is empty and the merge loses the files.
        commit_worktree(task.get("worktree") or "", f"worker {task['id']}: {task.get('title', '')}")
        ok, message = merge_branch(orch["workspace"], task["id"], f"merge {task['id']} ({task['title']})")
        append_blackboard(orch["workspace"], f"merge {task['id']}: {'ok' if ok else message}")
        if ok and "auto-resolved" in (message or ""):
            resolved.append(task["id"])
        if not ok:
            conflicts.append(task["id"])
    metrics = {
        "tasks": len(tasks),
        "done": sum(1 for task in tasks if task["status"] == "done"),
        "error": sum(1 for task in tasks if task["status"] == "error"),
        "conflicts": len(conflicts),
        "resolved": len(resolved),
        "parallelism": ORCH_MAX_PARALLEL,
    }
    success = not conflicts and all(task["status"] in ("done", "skipped") for task in tasks)
    error_text = "" if success else f"merge conflicts: {conflicts}"
    orch["status"] = "done" if success else "error"
    orch["metrics"] = json.dumps(metrics, ensure_ascii=False)
    orch["error"] = error_text
    # Publish the origin summary BEFORE flipping the stored status: a poller that
    # observes status=done must also see the orch-summary message (previously the
    # summary was written after status=done, a read-after-done race).
    await _publish_origin_summary(harness, orch, tasks)
    await harness.storage.update_orchestration(oid, metrics=orch["metrics"])
    await harness.storage.update_orchestration(oid, status=orch["status"], error=error_text)
    await harness.events.emit(oid, "orchestration.done", {"metrics": metrics, "conflicts": conflicts, "resolved": resolved})
    return success


async def on_session_event(harness, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
    if event_type not in ("done", "error"):
        return
    rows = await harness.storage._fetch(
        "SELECT id, orch_id FROM orchestration_tasks WHERE session_id=? LIMIT 1", (session_id,)
    )
    if not rows:
        return
    task = rows[0]
    if not task.get("orch_id"):
        return
    status = "done" if event_type == "done" else "error"
    text = (payload or {}).get("text") or (payload or {}).get("message") or ""
    await mark_task(harness, task["orch_id"], task["id"], status, str(text)[:2000])
