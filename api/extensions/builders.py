"""AI Builder: create skills and plugins inside hard-locked workspaces.

Security fence
--------------
* Every build runs in a dedicated workspace: the AI-skills directory for skills,
  and exactly one plugin directory for plugins.
* The agent only receives file tools (no shell, git, network or subagents).
* ``SafeWorkspace`` rejects absolute paths and ``..`` escapes for every tool.
* Builder sessions cannot change workspace or gate mode via the session API.
* Plugin builds are never auto-enabled; the manifest is forced to
  ``ai_generated=true`` / ``default_enabled=false`` when a build finishes.
* Every mutation is captured by the existing per-session snapshot manager, so
  builds can be rolled back step by step or as a whole.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import (
    AI_SKILLS_DIR,
    BUILDER_MAX_FILES,
    BUILDER_MAX_FILE_BYTES,
    BUILDER_REQUIREMENT_MAX_CHARS,
    GITIGNORE_PLUGINS_DIR,
    LOCAL_CONNECTORS_DIR,
    PLUGINS_DIR,
    PLUGIN_DIRS,
    prefix,
)
from core.contracts import AgentSpec
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["builders"])

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
BUILDER_TOOLS = [
    "read_file",
    "read_range",
    "search_symbol",
    "glob",
    "grep",
    "list_dir",
    "project_scan",
    "write_file",
    "edit_file",
    "multi_edit",
    "apply_patch",
    "move_path",
    "delete_path",
]
DANGEROUS_SUFFIXES = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".com", ".msi", ".bat", ".cmd",
    ".ps1", ".sh", ".bash", ".zsh", ".fish", ".pyc", ".pyo", ".class", ".jar",
}
SKIP_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", "node_modules"}

BUILDER_INSTRUCTIONS = """你是豪源（HaoYuan）的受限构建 Agent，只负责在当前工作区内创建或完善一个技能/插件。

硬性规则（不可违反）：
1. 只能读写当前工作区（workspace）内的文件，绝不能访问或修改任何其他目录。
2. 你没有 shell、git、网络、子代理工具；不要尝试请求它们，也不要用其他方式绕过。
3. 不要向用户提问；根据需求交付一个可用的最小实现，完成后用一两句话总结。
4. 不要修改工作区之外的任何插件、技能或源码；不要编辑其他插件。
5. 技能构建：写出目标 `<name>.md`，YAML frontmatter 必须包含 name（必须等于目标名称）/ title / description / kinds / triggers，正文写清适用场景、步骤、工具、验证清单与回滚方式。
6. 插件构建：实现可运行的 plugin.json + plugin.py（如需路由再加 routes.py），通过 `register(ctx)` 注册能力；插件必须保持 default_enabled=false，不要自动启用。
7. 插件必须使用平台契约：`ctx.ToolSpec(name=..., description=..., input_schema=<JSON Schema>)` 与 `ctx.AgentSpec(name=..., title=..., description=..., instructions=..., tools=[...], kind="general")`。不要 `import plugin_api`，不要定义回退的 SDK 数据类。
8. 输出文件应简洁、可维护、无外部依赖；不要写入二进制、脚本或符号链接。
"""


class SkillBuildBody(BaseModel):
    requirement: str = ""
    name: str = ""
    title: str = ""


class PluginBuildBody(BaseModel):
    requirement: str = ""
    name: str = ""
    title: str = ""
    source: str = "gitignored"


class RevertBody(BaseModel):
    session_id: str
    step: int | None = None
    all: bool = False


def _now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d%H%M%S")


def _clean_name(value: str, fallback_prefix: str) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_-]+", "-", text).strip("-_")
    text = re.sub(r"-{2,}", "-", text)
    if not text or not NAME_RE.match(text):
        return f"{fallback_prefix}-{_now_stamp()}"
    return text[:64]


def _meta(session: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(session.get("meta") or "{}")
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def _plugin_roots() -> dict[str, Path]:
    return {
        "tracked": Path(PLUGINS_DIR),
        "gitignored": Path(GITIGNORE_PLUGINS_DIR),
    }


def _plugin_root(source: str) -> Path:
    root = _plugin_roots().get(source)
    if root is None:
        raise ValueError("插件保存位置不合法")
    return root


def _plugin_exists(name: str) -> bool:
    for directory in PLUGIN_DIRS:
        if (Path(directory) / name).exists():
            return True
    return False


def _within(target: Path, root: Path) -> bool:
    try:
        resolved = target.resolve()
        base = root.resolve()
    except OSError:
        return False
    return resolved == base or base in resolved.parents


def _validate_requirement(requirement: str) -> str:
    text = (requirement or "").strip()
    if len(text) < 6:
        raise ValueError("请至少写 6 个字的构建需求")
    if len(text) > BUILDER_REQUIREMENT_MAX_CHARS:
        raise ValueError(f"需求过长，最多 {BUILDER_REQUIREMENT_MAX_CHARS} 字符")
    return text


def _skill_prompt(name: str, title: str, requirement: str) -> str:
    return (
        "【AI 技能构建任务】\n"
        f"目标技能名称（必须使用）：{name}\n"
        f"技能标题：{title or name}\n"
        f"目标文件：{name}.md（只能写入当前技能目录）\n\n"
        f"用户需求：\n{requirement}\n\n"
        "交付要求：\n"
        f"1. 创建或完善 {name}.md，frontmatter 的 name 必须严格等于 {name}。\n"
        "2. kinds 使用 dev / plan / * 之一；triggers 写 2-6 个可命中用户请求的关键词。\n"
        "3. 正文包含：适用场景、执行步骤、推荐工具/命令、验证清单、失败回滚。\n"
        "4. 只使用当前工作区内的文件，不要运行 shell、不要联网、不要修改其他目录。\n"
        "5. 完成后用一句话说明该技能何时触发、如何使用。"
    )


def _connector_prompt(name: str, title: str, requirement: str) -> str:
    return (
        "【AI 连接器构建任务】\n"
        f"目标连接器名称（plugin.json 的 name 必须一致）：{name}\n"
        f"连接器标题：{title or name}\n"
        "目标目录：当前工作区（本地连接器目录）\n\n"
        f"用户需求：\n{requirement}\n\n"
        "交付要求：\n"
        f"1. plugin.json 必须包含 kind=\"connector\"，name 严格等于 {name}，并保留 connector 段。\n"
        "2. connector.auth.fields 声明所需凭据；secret=true 的字段只写入本地保险库，不要写进代码。\n"
        "3. plugin.py 通过 register(ctx) 用 ctx.register_tool 注册工具；禁止硬编码密钥、禁止 shell/网络直连其他目录。\n"
        "4. 默认关闭（default_enabled=false），启用前需要人工复核。\n"
        "5. 完成后用一句话说明连接器能做什么、需要哪些凭据。\n"
    )


def _plugin_prompt(name: str, title: str, requirement: str, source: str) -> str:
    where = "仓库插件目录（api/plugins，会提交到 Git）" if source == "tracked" else "本地插件目录（api/gitignore_plugins，不提交到 Git）"
    return (
        "【AI 插件构建任务】\n"
        f"目标插件名称（plugin.json 的 name 必须一致）：{name}\n"
        f"插件标题：{title or name}\n"
        f"目标目录：当前工作区（{where} 下的独立目录，已预置骨架）\n\n"
        f"用户需求：\n{requirement}\n\n"
        "交付要求：\n"
        "1. 完善 plugin.json 与 plugin.py，实现 register(ctx)；需要路由时增加 routes.py 并声明 \"routes\": \"routes.py\"。\n"
        "2. 如贡献工具，使用 ctx.register_tool(ctx.ToolSpec(name=..., description=..., input_schema=<JSON Schema>), handler)；如贡献 Agent，使用 ctx.register_agent(ctx.AgentSpec(name=..., title=..., description=..., instructions=..., tools=[...], kind=\"general\"))。\n"
        "3. 不要 import plugin_api，也不要自定义 ToolSpec/AgentSpec 回退类；必须使用 ctx 暴露的契约类型。\n"
        "4. 插件必须保持 \"default_enabled\": false，绝对不要自动启用或修改其他插件。\n"
        "4. 只使用当前工作区内的文件；禁止 shell、git、网络与子代理。\n"
        "5. 完成后用一句话说明插件功能、注册了哪些贡献、用户如何启用。"
    )


async def _create_session(
    harness: Any,
    *,
    build_type: str,
    target: str,
    title: str,
    workspace: Path,
    source: str = "",
) -> dict[str, Any]:
    from configs.models import resolve

    provider, model = resolve("", "")
    meta = {
        "builder": build_type,
        "target": target,
        "target_root": str(workspace),
        "source": source,
        "agent": "builder",
        "ai_builder": True,
        "requested_provider": "",
        "requested_model": "",
    }
    session = await harness.manager.create_session(
        kind="dev",
        title=title,
        provider=provider,
        model=model,
        workspace=str(workspace),
        gate_mode="allow_all",
        meta=meta,
    )
    await harness.events.emit(session["id"], "session.created", {"session": session})
    return session


async def _kickoff(harness: Any, session: dict[str, Any], content: str) -> None:
    message = await harness.storage.add_message(session["id"], "", "user", content)
    await harness.events.emit(
        session["id"],
        "message.saved",
        {"msg_id": message["id"], "role": "user", "content": content, "appended": False},
    )
    harness.manager.enqueue(session["id"])


def _normalise_permissions(root: Path, notes: list[str]) -> None:
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            try:
                path.unlink()
                notes.append(f"移除符号链接 {path.relative_to(root)}")
            except OSError:
                pass
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            if path.is_dir():
                path.chmod(0o755)
            elif path.is_file():
                path.chmod(0o644)
        except OSError:
            continue


def _prune_unsafe(root: Path, notes: list[str]) -> None:
    for current, dirs, names in list(os.walk(root)):
        current_path = Path(current)
        for directory in list(dirs):
            if directory in SKIP_DIRS:
                shutil.rmtree(current_path / directory, ignore_errors=True)
                dirs.remove(directory)
        for name in names:
            path = current_path / name
            if path.is_symlink() or path.suffix.lower() in DANGEROUS_SUFFIXES:
                try:
                    path.unlink()
                    notes.append(f"移除不安全文件 {path.relative_to(root)}")
                except OSError:
                    pass


async def _finalize(harness: Any, session: dict[str, Any]) -> tuple[bool, list[str]]:
    meta = _meta(session)
    build_type = str(meta.get("builder") or "")
    target = str(meta.get("target") or "")
    if build_type not in ("skill", "plugin") or not NAME_RE.match(target):
        return True, []
    workspace = Path(str(session.get("workspace") or "")).expanduser()
    notes: list[str] = []
    if build_type == "skill":
        if not _within(workspace, AI_SKILLS_DIR):
            return False, ["构建工作区不在技能目录内"]
        if not workspace.is_dir():
            return False, ["构建工作区不存在"]
        _prune_unsafe(workspace, notes)
        _normalise_permissions(workspace, notes)
        target_file = workspace / f"{target}.md"
        if not target_file.is_file():
            return False, ["AI 未写出目标技能文件，请回滚后重试"]
        try:
            harness.skills.load_all()
        except Exception as exc:
            return False, [f"技能加载失败: {exc}"]
        skill = harness.skills.get(target)
        if skill is None:
            return False, [f"技能 frontmatter 的 name 必须等于 {target}"]
        if skill.source != "ai":
            return False, ["技能未落入 AI 技能目录"]
        return True, notes + [f"技能 {target} 已就绪"]
    if build_type == "connector":
        root = Path(LOCAL_CONNECTORS_DIR)
        if not _within(workspace, root) or workspace.parent.resolve() != root.resolve():
            return False, ["构建工作区不在本地连接器目录内"]
        if not workspace.is_dir():
            return False, ["构建工作区不存在"]
        _prune_unsafe(workspace, notes)
        manifest_path = workspace / "plugin.json"
        if not manifest_path.is_file():
            return False, ["AI 未生成 plugin.json，请回滚后重试"]
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return False, [f"plugin.json 无法解析: {exc}"]
        if not isinstance(manifest, dict):
            return False, ["plugin.json 必须是对象"]
        if str(manifest.get("kind") or "") != "connector":
            return False, ["AI 生成的清单必须声明 kind=connector"]
        if str(manifest.get("name") or "") != target:
            return False, [f"plugin.json 的 name 必须等于 {target}"]
        if not isinstance(manifest.get("connector"), dict):
            return False, ["connector 段缺失"]
        files = [p for p in workspace.rglob("*") if p.is_file()]
        if len(files) > BUILDER_MAX_FILES:
            return False, [f"连接器文件数量超过上限 {BUILDER_MAX_FILES}"]
        for path in files:
            try:
                if path.stat().st_size > BUILDER_MAX_FILE_BYTES:
                    return False, [f"文件过大: {path.relative_to(workspace)}"]
            except OSError:
                continue
        manifest["ai_generated"] = True
        manifest["default_enabled"] = False
        manifest["build_session"] = str(session.get("id") or "")
        manifest.setdefault("version", "0.1.0")
        manifest.setdefault("author", "HaoYuan AI")
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _normalise_permissions(workspace, notes)
        try:
            existing = harness.plugins.manifests.get(target)
            if existing is not None:
                refreshed = dict(manifest)
                refreshed["name"] = target
                refreshed["_dir"] = str(workspace)
                refreshed["_source"] = existing.get("_source") or "connector"
                harness.plugins.manifests[target] = refreshed
                harness.plugins.sources[target] = refreshed["_source"]
            harness.plugins.discover()
        except Exception as exc:
            return False, [f"连接器发现失败: {exc}"]
        return True, notes + [f"连接器 {target} 已生成（默认关闭，需人工复核后启用）"]

    root = _plugin_root(str(meta.get("source") or "gitignored"))
    if not _within(workspace, root) or workspace.parent.resolve() != root.resolve():
        return False, ["构建工作区不在指定的插件目录内"]
    if not workspace.is_dir():
        return False, ["构建工作区不存在"]
    _prune_unsafe(workspace, notes)
    manifest_path = workspace / "plugin.json"
    if not manifest_path.is_file():
        return False, ["AI 未生成 plugin.json，请回滚后重试"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, [f"plugin.json 无法解析: {exc}"]
    if not isinstance(manifest, dict):
        return False, ["plugin.json 必须是对象"]
    if str(manifest.get("name") or "") != target:
        return False, [f"plugin.json 的 name 必须等于 {target}"]
    files = [p for p in workspace.rglob("*") if p.is_file()]
    if len(files) > BUILDER_MAX_FILES:
        return False, [f"插件文件数量超过上限 {BUILDER_MAX_FILES}"]
    for path in files:
        try:
            if path.stat().st_size > BUILDER_MAX_FILE_BYTES:
                return False, [f"文件过大: {path.relative_to(workspace)}"]
        except OSError:
            continue
    manifest["ai_generated"] = True
    manifest["default_enabled"] = False
    manifest["build_session"] = str(session.get("id") or "")
    manifest.setdefault("version", "0.1.0")
    manifest.setdefault("author", "HaoYuan AI")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _normalise_permissions(workspace, notes)
    try:
        # discover() 会跳过已存在的同名清单；AI 可能刚改过 plugin.json，
        # 因此这里必须用磁盘上的最新内容刷新内存清单（contributes/routes/requires）。
        existing = harness.plugins.manifests.get(target)
        if existing is not None:
            refreshed = dict(manifest)
            refreshed["name"] = target
            refreshed["_dir"] = str(workspace)
            refreshed["_source"] = existing.get("_source") or str(meta.get("source") or "gitignored")
            harness.plugins.manifests[target] = refreshed
            harness.plugins.sources[target] = refreshed["_source"]
        harness.plugins.discover()
    except Exception as exc:
        return False, [f"插件发现失败: {exc}"]
    return True, notes + [f"插件 {target} 已生成（默认关闭，需人工复核后启用）"]


@router.get("/builders/info")
async def builder_info():
    return ok(
        {
            "agent": "builder",
            "tools": BUILDER_TOOLS,
            "skills_dir": str(AI_SKILLS_DIR),
            "plugin_sources": [
                {
                    "id": "gitignored",
                    "label": "本地插件目录",
                    "path": str(GITIGNORE_PLUGINS_DIR),
                    "description": "本机私有，不提交到 Git；AI 新建插件默认放在这里。",
                },
                {
                    "id": "tracked",
                    "label": "仓库插件目录",
                    "path": str(PLUGINS_DIR),
                    "description": "随仓库提交，适合团队共享的插件。",
                },
            ],
            "safety": {
                "workspace_locked": True,
                "shell_disabled": True,
                "network_disabled": True,
                "plugin_auto_enable": False,
                "rollback": True,
            },
        }
    )


@router.post("/builders/skills")
async def build_skill(body: SkillBuildBody):
    from core.harness import get_harness

    try:
        requirement = _validate_requirement(body.requirement)
        name = _clean_name(body.name, "ai-skill")
        title = (body.title or "").strip()[:120] or name
        harness = await get_harness()
        harness.skills.load_all()
        if harness.skills.get(name):
            return fail(f"技能 {name} 已存在，请换一个名称", 409)
    except ValueError as exc:
        return fail(str(exc), 400)
    AI_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    session = await _create_session(
        harness,
        build_type="skill",
        target=name,
        title=f"AI 技能 · {title}",
        workspace=AI_SKILLS_DIR,
    )
    await _kickoff(harness, session, _skill_prompt(name, title, requirement))
    return ok(
        {
            "session_id": session["id"],
            "type": "skill",
            "name": name,
            "title": title,
            "workspace": str(AI_SKILLS_DIR),
            "source": "ai",
        },
        "AI 技能构建已启动",
    )


@router.post("/builders/plugins")
async def build_plugin(body: PluginBuildBody):
    from core.harness import get_harness

    try:
        requirement = _validate_requirement(body.requirement)
        source = body.source if body.source in ("tracked", "gitignored") else "gitignored"
        root = _plugin_root(source)
        name = _clean_name(body.name, "ai-plugin")
        title = (body.title or "").strip()[:120] or name
        if _plugin_exists(name):
            return fail(f"插件 {name} 已存在，不能覆盖其他插件，请换一个名称", 409)
    except ValueError as exc:
        return fail(str(exc), 400)
    root.mkdir(parents=True, exist_ok=True)
    workspace = root / name
    if workspace.exists():
        return fail(f"目标目录已存在：{workspace}", 409)
    workspace.mkdir(parents=True, exist_ok=False)
    harness = await get_harness()
    session = await _create_session(
        harness,
        build_type="plugin",
        target=name,
        title=f"AI 插件 · {title}",
        workspace=workspace,
        source=source,
    )
    manifest = {
        "name": name,
        "title": title,
        "version": "0.1.0",
        "description": f"AI 生成插件：{requirement[:120]}",
        "author": "HaoYuan AI",
        "requires": [],
        "default_enabled": False,
        "backend": "plugin.py",
        "ai_generated": True,
        "build_session": session["id"],
        "contributes": {"tools": [], "agents": [], "routes": [], "skills": False},
    }
    (workspace / "plugin.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (workspace / "plugin.py").write_text(
        "from __future__ import annotations\n\n\ndef register(ctx) -> None:\n    \"\"\"由 AI Builder 生成；在此注册工具、Agent、路由等能力。\"\"\"\n    pass\n",
        encoding="utf-8",
    )
    (workspace / "README.md").write_text(
        f"# {title}\n\n> 由 AI Builder 生成，默认关闭。启用前请复核源码。\n\n## 需求\n\n{requirement}\n",
        encoding="utf-8",
    )
    try:
        harness.plugins.discover()
    except Exception:
        pass
    await _kickoff(harness, session, _plugin_prompt(name, title, requirement, source))
    return ok(
        {
            "session_id": session["id"],
            "type": "plugin",
            "name": name,
            "title": title,
            "workspace": str(workspace),
            "source": source,
        },
        "AI 插件构建已启动",
    )


@router.post("/builders/connectors")
async def build_connector(body: PluginBuildBody):
    from core.harness import get_harness

    try:
        requirement = _validate_requirement(body.requirement)
        name = _clean_name(body.name, "ai-connector")
        title = (body.title or "").strip()[:120] or name
        root = Path(LOCAL_CONNECTORS_DIR)
        if (root / name).exists():
            return fail(f"连接器 {name} 已存在，请换一个名称", 409)
    except ValueError as exc:
        return fail(str(exc), 400)
    root.mkdir(parents=True, exist_ok=True)
    workspace = root / name
    if workspace.exists():
        return fail(f"目标目录已存在：{workspace}", 409)
    workspace.mkdir(parents=True, exist_ok=False)
    harness = await get_harness()
    session = await _create_session(
        harness,
        build_type="connector",
        target=name,
        title=f"AI 连接器 · {title}",
        workspace=workspace,
        source="local",
    )
    manifest = {
        "name": name,
        "title": title,
        "version": "0.1.0",
        "kind": "connector",
        "description": f"AI 生成连接器：{requirement[:120]}",
        "author": "HaoYuan AI",
        "requires": [],
        "default_enabled": False,
        "backend": "plugin.py",
        "ai_generated": True,
        "build_session": session["id"],
        "connector": {
            "category": "other",
            "scope": "local",
            "auth": {
                "modes": ["token"],
                "default": "token",
                "fields": [
                    {"key": "token", "label": "Token", "secret": True, "required": True}
                ],
            },
            "capabilities": [],
            "tools": [],
        },
        "permissions": ["tools"],
        "contributes": {"tools": 0},
    }
    (workspace / "plugin.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (workspace / "plugin.py").write_text(
        "from __future__ import annotations\n\n\ndef register(ctx) -> None:\n    \"\"\"由 AI Builder 生成；在此用 ctx.register_tool 注册连接器能力。\"\"\"\n    pass\n",
        encoding="utf-8",
    )
    (workspace / "README.md").write_text(
        f"# {title}\n\n> 由 AI Builder 生成，默认关闭。启用前请复核源码与凭据范围。\n\n## 需求\n\n{requirement}\n",
        encoding="utf-8",
    )
    try:
        harness.plugins.discover()
    except Exception:
        pass
    await _kickoff(harness, session, _connector_prompt(name, title, requirement))
    return ok(
        {
            "session_id": session["id"],
            "type": "connector",
            "name": name,
            "title": title,
            "workspace": str(workspace),
            "source": "local",
        },
        "AI 连接器构建已启动",
    )


def _snapshot_steps(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        step = int(row.get("step") or 0)
        grouped.setdefault(step, []).append(
            {
                "rel_path": row.get("rel_path") or row.get("path") or "",
                "kind": row.get("kind") or "modified",
                "existed": bool(row.get("existed")),
                "note": row.get("note") or "",
                "created_at": row.get("created_at") or "",
            }
        )
    return [
        {"step": step, "files": files}
        for step, files in sorted(grouped.items(), reverse=True)
    ]


@router.get("/builders/history")
async def build_history(type: str = "skill", target: str = ""):
    from core.harness import get_harness

    build_type = "plugin" if type == "plugin" else "skill"
    target = (target or "").strip()
    if not target:
        return fail("缺少 target", 400)
    harness = await get_harness()
    sessions = await harness.storage.list_sessions(include_hidden=True)
    builds: list[dict[str, Any]] = []
    for session in sessions:
        meta = _meta(session)
        if meta.get("builder") != build_type or str(meta.get("target") or "") != target:
            continue
        try:
            rows = await harness.storage.list_file_snapshots(session["id"], limit=1000)
        except Exception:
            rows = []
        builds.append(
            {
                "session_id": session["id"],
                "title": session.get("title") or target,
                "status": session.get("status") or "idle",
                "source": meta.get("source") or "",
                "workspace": session.get("workspace") or "",
                "created_at": session.get("created_at") or "",
                "updated_at": session.get("updated_at") or "",
                "steps": _snapshot_steps(rows),
            }
        )
    builds.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return ok({"type": build_type, "target": target, "builds": builds})


@router.post("/builders/revert")
async def build_revert(body: RevertBody):
    from core.harness import get_harness

    harness = await get_harness()
    session = await harness.manager.get_session(body.session_id)
    if not session:
        return fail("构建会话不存在", 404)
    meta = _meta(session)
    build_type = str(meta.get("builder") or "")
    target = str(meta.get("target") or "")
    if build_type not in ("skill", "plugin"):
        return fail("该会话不是 AI 构建会话", 400)
    if build_type == "plugin":
        if harness.plugins.enabled.get(target) or harness.plugins.loaded.get(target):
            return fail("请先关闭该插件，再执行历史回滚", 400)
    if body.all:
        steps = [
            int(item["step"])
            for item in _snapshot_steps(await harness.storage.list_file_snapshots(body.session_id, limit=1000))
        ]
        messages: list[str] = []
        for step in steps:
            try:
                messages.extend(await harness.snapshots.revert_step(body.session_id, step))
            except Exception as exc:
                messages.append(f"step {step} 回滚失败: {exc}")
    else:
        try:
            step = int(body.step) if body.step is not None else None
        except (TypeError, ValueError):
            return fail("step 不合法", 400)
        messages = await harness.snapshots.revert_step(body.session_id, step)
    if not messages:
        return fail("没有可回滚的快照", 404)
    harness.refresh_catalogs()
    await harness.events.emit(
        body.session_id,
        "builder.reverted",
        {"step": body.step, "all": bool(body.all), "messages": messages[:20]},
    )
    return ok({"messages": messages[:50]}, "历史回滚完成")


def setup(harness) -> None:
    """Register the AI builder as a built-in engine capability (not a plugin)."""
    if getattr(harness, "_builder_ready", False):
        return
    harness.agents.register(
        AgentSpec(
            name="builder",
            title="HaoYuan AI Builder",
            description="受限的技能/插件构建 Agent：仅能写入目标工作区，无 shell / 网络能力。",
            instructions=BUILDER_INSTRUCTIONS,
            tools=BUILDER_TOOLS,
            auto_skills=False,
            kind="general",
        )
    )

    async def on_session_finished(session_id: str) -> None:
        try:
            session = await harness.storage.get_session(session_id)
            if not session:
                return
            meta = _meta(session)
            if meta.get("builder") not in ("skill", "plugin", "connector"):
                return
            ok_result, messages = await _finalize(harness, session)
            harness.refresh_catalogs()
            await harness.events.emit(
                session_id,
                "builder.finalized",
                {
                    "ok": ok_result,
                    "type": meta.get("builder"),
                    "target": meta.get("target"),
                    "messages": messages,
                },
            )
        except Exception:
            return

    harness.plugin_hooks.setdefault("session.finished", []).append(on_session_finished)
    harness._builder_ready = True
