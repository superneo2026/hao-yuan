# api/extensions/roles.py
"""角色 / 团队中心：从扩展中心拉取目录、下载安装到本地，并把角色注册为 Agent。

- GET    /api/roles                          市场目录 + 本地已安装
- POST   /api/roles/install                  下载并安装（角色/团队）
- DELETE /api/roles/{rtype}/{name}           卸载
- POST   /api/roles/{rtype}/{name}/publish   打包上传到扩展中心（待审核）
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import re
import shutil
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import DATA_DIR, DEFAULT_AGENT, EXTENSION_URL, PLUGIN_CENTER_APP_KEY, PLUGIN_PACKAGE_MAX_BYTES, prefix
from configs.models import resolve
from core.capabilities import registry
from core.contracts import AgentSpec
from core.harness import get_harness
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["roles"])

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
ROLES_DIR = Path(DATA_DIR) / "roles"
PLURAL = {"role": "roles", "team": "teams"}
RESERVED = {"coding", "general", "planner", "robot"}
# 安全默认工具集：只读勘察 + 网络核验 + 子任务，授予写/执行需后续显式扩展。
DEFAULT_TOOLS = [
    "system_info", "calculator", "now", "echo", "web_fetch", "run_shell_readonly",
    "read_file", "read_range", "grep", "glob", "list_dir", "task", "ask_user",
]

# 系统内置团队（开箱即用的常用协作组合，成员取自系统内置角色）
SYSTEM_TEAMS: list[dict[str, Any]] = [
    {
        "name": "dev-team", "display_name": "软件开发团队",
        "description": "需求拆解、编码实现与验证的一体化开发协作。",
        "lead": "coding", "members": ["coding", "general"], "category": "02-Engineering",
    },
    {
        "name": "content-team", "display_name": "内容创作团队",
        "description": "选题策划、文案撰写与演示设计一体化。",
        "lead": "general", "members": ["general", "ppt_designer"], "category": "06-ContentCreative",
    },
    {
        "name": "research-team", "display_name": "研究分析团队",
        "description": "资料调研、要点提炼与结论汇总。",
        "lead": "general", "members": ["general", "coding"], "category": "04-DataAI",
    },
    {
        "name": "office-team", "display_name": "办公汇报团队",
        "description": "文档整理与汇报 PPT 的高效交付。",
        "lead": "general", "members": ["general", "ppt_designer"], "category": "10-ProjectQuality",
    },
]


def _system_teams() -> list[dict[str, Any]]:
    return [
        {
            "name": team["name"], "display_name": team["display_name"], "description": team["description"],
            "version": "1.0.0", "author": "HaoYuan", "category": team["category"], "tags": [],
            "type": "team", "builtin": True, "path": "",
            "team": {"leadRoleId": team["lead"], "memberRoleIds": team["members"]},
        }
        for team in SYSTEM_TEAMS
    ]


def _role_meta(harness) -> dict[str, dict[str, Any]]:
    """name -> {name, title, description, kind}，内置角色 + 已安装角色。"""
    meta: dict[str, dict[str, Any]] = {}
    for spec in harness.agents.list():
        name = str(spec.get("name") or "")
        if not name:
            continue
        meta[name] = {
            "name": name,
            "title": spec.get("title") or name,
            "description": spec.get("description") or "",
            "kind": spec.get("kind") or "",
        }
    for entry in _installed("role"):
        prev = meta.get(entry["name"], {})
        meta[entry["name"]] = {
            "name": entry["name"],
            "title": entry.get("display_name") or entry["name"],
            "description": entry.get("description") or prev.get("description") or "",
            "kind": prev.get("kind") or "",
        }
    return meta


def _roster_meta(team_info: dict[str, Any] | None, meta: dict[str, dict[str, Any]]) -> dict[str, Any]:
    info = team_info or {}
    lead = str(info.get("leadRoleId") or info.get("leadAgent") or "")
    members = info.get("memberRoleIds") or info.get("memberAgents") or []

    def one(name: str) -> dict[str, Any]:
        return meta.get(name) or {"name": name, "title": name, "description": "", "kind": ""}

    return {
        "lead": one(lead) if lead else None,
        "members": [one(str(m)) for m in members if str(m)],
    }


def _type_dir(rtype: str) -> Path:
    return ROLES_DIR / rtype


def _read_manifest(directory: Path) -> dict[str, Any] | None:
    path = directory / "plugin.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _entry(directory: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    author = manifest.get("author")
    return {
        "name": manifest.get("name") or directory.name,
        "display_name": manifest.get("displayName") or manifest.get("title") or directory.name,
        "description": manifest.get("description") or "",
        "version": manifest.get("version") or "1.0.0",
        "author": author.get("name") if isinstance(author, dict) else (author or ""),
        "category": manifest.get("categoryId") or manifest.get("category") or "other",
        "tags": manifest.get("tags") or [],
        "type": directory.parent.name,
        "team": manifest.get("teamInfo") or None,
        "path": str(directory),
        "model": manifest.get("model") or "",
        "skills": manifest.get("skills") or [],
        "knowledge": manifest.get("knowledge") or [],
        "tools": manifest.get("tools") or [],
        "memory": bool(manifest.get("memory")),
        "temperature": manifest.get("temperature"),
        "effort": manifest.get("effort") or "",
        "avatar": manifest.get("avatar") or "",
        "color": manifest.get("color") or "",
    }


def _installed(rtype: str) -> list[dict[str, Any]]:
    base = _type_dir(rtype)
    if not base.is_dir():
        return []
    items = []
    for directory in sorted(base.iterdir()):
        manifest = _read_manifest(directory)
        if directory.is_dir() and manifest:
            items.append(_entry(directory, manifest))
    return items


def _prompt_of(directory: Path) -> str:
    agents = directory / "agents"
    if agents.is_dir():
        for md in sorted(agents.glob("*.md")):
            text = md.read_text(encoding="utf-8", errors="replace")
            if text.startswith("---"):
                end = text.find("\n---", 3)
                if end != -1:
                    text = text[end + 4:]
            return text.strip()
    manifest = _read_manifest(directory) or {}
    return str(manifest.get("description") or "")


def _register(harness, directory: Path) -> None:
    manifest = _read_manifest(directory)
    if not manifest:
        return
    name = str(manifest.get("name") or directory.name)
    if not NAME_RE.match(name) or name in RESERVED:
        return
    tools = manifest.get("tools")
    skills = manifest.get("skills")
    knowledge = manifest.get("knowledge")
    temperature = manifest.get("temperature")
    harness.agents.register(
        AgentSpec(
            name=name,
            title=str(manifest.get("displayName") or manifest.get("title") or name),
            description=str(manifest.get("description") or ""),
            instructions=_prompt_of(directory),
            tools=list(tools) if isinstance(tools, list) and tools else list(DEFAULT_TOOLS),
            auto_skills=False,
            kind="general",
            source=f"role:{name}",
            model=str(manifest.get("model") or ""),
            skills=[str(item) for item in skills] if isinstance(skills, list) else [],
            knowledge=[str(item) for item in knowledge] if isinstance(knowledge, list) else [],
            temperature=float(temperature) if isinstance(temperature, (int, float)) else None,
            effort=str(manifest.get("effort") or ""),
        )
    )


def register_installed(harness) -> None:
    base = _type_dir("role")
    if not base.is_dir():
        return
    for directory in base.iterdir():
        if directory.is_dir() and _read_manifest(directory):
            _register(harness, directory)


class InstallBody(BaseModel):
    type: str
    name: str
    center_url: str = ""
    download_url: str = ""


def _builtin_agents(harness) -> list[dict[str, Any]]:
    out = []
    for spec in harness.agents.list():
        if str(spec.get("source") or "").startswith("role:"):
            continue
        out.append(
            {
                "name": spec.get("name"),
                "title": spec.get("title") or spec.get("name"),
                "description": spec.get("description") or "",
                "kind": spec.get("kind") or "",
                "source": spec.get("source") or "core",
            }
        )
    return out


def _default_name(harness) -> str:
    name = getattr(harness, "default_agent", None) or DEFAULT_AGENT
    names = {spec.get("name") for spec in harness.agents.list()}
    return name if name in names else DEFAULT_AGENT


async def _default_team(harness) -> str:
    team = await harness.storage.get_setting("default_team", "")
    if team:
        return team
    # 兼容历史 default_executor=team:NAME 存储
    executor = await harness.storage.get_setting("default_executor", "")
    return executor.split(":", 1)[1] if executor.startswith("team:") else ""


async def _selected_teams(harness) -> list[str]:
    """读取“已选用团队”（在角色中心多选，用于对话执行者二级菜单）。"""
    raw = await harness.storage.get_setting("selected_teams", "")
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    valid = _team_names()
    teams: list[str] = []
    for name in data:
        name = str(name or "").strip()
        if name and name in valid and name not in teams:
            teams.append(name)
    return teams


def _write_package(rtype: str, name: str, manifest: dict[str, Any], instructions: str | None) -> Path:
    directory = _type_dir(rtype) / name
    (directory / "agents").mkdir(parents=True, exist_ok=True)
    (directory / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if instructions is not None:
        (directory / "agents" / f"{name}.md").write_text(instructions, encoding="utf-8", newline="\n")
    return directory


def _versions_dir(rtype: str, name: str) -> Path:
    return _type_dir(rtype) / name / ".versions"


def _snapshot_version(rtype: str, name: str) -> str:
    """Copy the current package into .versions/<stamp>-<version> before overwrite."""
    directory = _type_dir(rtype) / name
    manifest = _read_manifest(directory) or {}
    version = str(manifest.get("version") or "1.0.0")
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    target = _versions_dir(rtype, name) / f"{stamp}-{version}"
    target.mkdir(parents=True, exist_ok=True)
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(directory)
        if relative.parts and relative.parts[0] == ".versions":
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    return target.name


def _list_versions(rtype: str, name: str) -> list[dict[str, Any]]:
    base = _versions_dir(rtype, name)
    if not base.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for directory in sorted(base.iterdir(), reverse=True):
        if not directory.is_dir():
            continue
        manifest = _read_manifest(directory) or {}
        stamp = directory.name.split("-", 1)[0]
        items.append(
            {
                "id": directory.name,
                "version": manifest.get("version") or "",
                "display_name": manifest.get("displayName") or name,
                "created_at": stamp,
            }
        )
    return items


def _restore_version(rtype: str, name: str, version_id: str) -> bool:
    source = _versions_dir(rtype, name) / version_id
    if not source.is_dir() or not _read_manifest(source):
        return False
    target = _type_dir(rtype) / name
    for path in target.glob("*"):
        if path.name == ".versions":
            continue
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    for path in source.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    return True


PROCESS_STRATEGIES = ("auto", "parallel", "hierarchical", "sequential")


class RoleBody(BaseModel):
    type: str = "role"
    name: str = ""
    display_name: str = ""
    description: str = ""
    category: str = "other"
    tags: list[str] = []
    instructions: str = ""
    # Role-level tuning (also stored for teams that reference this role).
    model: str = ""
    skills: list[str] = []
    knowledge: list[str] = []
    tools: list[str] = []
    memory: bool = False
    temperature: float | None = None
    effort: str = ""
    avatar: str = ""
    color: str = ""
    # Team-level fields.
    lead: str = ""
    members: list[str] = []
    duties: dict[str, str] = {}
    process: str = "auto"
    team_instructions: str = ""
    team_skills: list[str] = []
    team_tools: list[str] = []
    team_knowledge: list[str] = []
    success_criteria: list[str] = []


class DefaultBody(BaseModel):
    name: str


class CloneBody(BaseModel):
    source: str
    to: str = ""
    type: str = "role"


class RollbackBody(BaseModel):
    version: str


def _manifest_from(
    body: RoleBody, name: str, tools: list[str] | None = None, version: str = "1.0.0"
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "name": name,
        "version": version,
        "displayName": body.display_name or name,
        "description": body.description or "",
        "categoryId": body.category or "other",
        "tags": body.tags or [],
        "author": {"name": "user"},
    }
    role_tools = body.tools or (tools or [])
    if role_tools:
        manifest["tools"] = role_tools
    for key in ("model", "effort", "avatar", "color"):
        value = str(getattr(body, key) or "").strip()
        if value:
            manifest[key] = value
    for key in ("skills", "knowledge"):
        value = getattr(body, key) or []
        if value:
            manifest[key] = value
    if body.memory:
        manifest["memory"] = True
    if body.temperature is not None:
        manifest["temperature"] = body.temperature
    if body.type == "team":
        duties = {
            str(role).strip(): str(duty).strip()
            for role, duty in (body.duties or {}).items()
            if str(role).strip() and str(duty).strip()
        }
        manifest["teamInfo"] = {
            "leadRoleId": body.lead or "",
            "memberRoleIds": body.members or [],
            "duties": duties,
            "process": body.process if body.process in PROCESS_STRATEGIES else "auto",
            "instructions": body.team_instructions or "",
            "skills": body.team_skills or [],
            "tools": body.team_tools or [],
            "knowledge": body.team_knowledge or [],
            "successCriteria": body.success_criteria or [],
        }
        if body.team_tools:
            manifest["tools"] = body.team_tools
    return manifest


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(part) for part in parts[:3]) or (1, 0, 0)


def _bump_version(value: str) -> str:
    major, minor, patch = _version_tuple(value)
    return f"{major}.{minor}.{patch + 1}"


def _role_names(harness) -> set[str]:
    return {str(spec.get("name") or "") for spec in harness.agents.list()}


def _team_issues(harness, body: RoleBody) -> list[str]:
    """Validate a team definition; return human-readable problems."""
    issues: list[str] = []
    lead = str(body.lead or "").strip()
    members = [str(item or "").strip() for item in (body.members or []) if str(item or "").strip()]
    roster = list(dict.fromkeys([lead, *members])) if lead else list(dict.fromkeys(members))
    if not lead:
        issues.append("请为专家团选择一位团长")
    if len(roster) < 2:
        issues.append("专家团至少需要 2 位成员")
    if body.process not in PROCESS_STRATEGIES:
        issues.append("流程策略不合法（auto/parallel/hierarchical/sequential）")
    known = _role_names(harness)
    missing = [name for name in roster if name not in known]
    if missing:
        issues.append("以下成员角色不存在：" + "、".join(missing))
    unknown_duty = [name for name in (body.duties or {}) if name not in roster]
    if unknown_duty:
        issues.append("以下职责对应的成员不在名册中：" + "、".join(unknown_duty))
    return issues


_MARKET_CACHE: dict[str, Any] = {"roles": [], "teams": [], "fetched_at": 0.0}
_MARKET_TTL = 300.0
_MARKET_REFRESHING = False
_MARKET_TIMEOUT = httpx.Timeout(1.5, connect=0.8)


async def _fetch_market(center: str) -> dict[str, list]:
    market: dict[str, list] = {"roles": [], "teams": []}
    try:
        async with httpx.AsyncClient(timeout=_MARKET_TIMEOUT, trust_env=False) as client:
            async def one(plural: str) -> list:
                try:
                    resp = await client.get(f"{center}/api/plugin-center/{plural}")
                    if resp.status_code == 200:
                        return (resp.json().get("data") or {}).get("items") or []
                except Exception:
                    return []
                return []

            roles, teams = await asyncio.gather(one("roles"), one("teams"))
            market["roles"] = roles
            market["teams"] = teams
    except Exception:
        pass
    return market


async def _refresh_market(center: str) -> dict[str, list]:
    global _MARKET_REFRESHING
    _MARKET_REFRESHING = True
    try:
        fresh = await _fetch_market(center)
        if fresh.get("roles") or fresh.get("teams") or not (_MARKET_CACHE["roles"] or _MARKET_CACHE["teams"]):
            _MARKET_CACHE["roles"] = fresh.get("roles") or []
            _MARKET_CACHE["teams"] = fresh.get("teams") or []
        _MARKET_CACHE["fetched_at"] = time.time()
    finally:
        _MARKET_REFRESHING = False
    return {"roles": list(_MARKET_CACHE["roles"]), "teams": list(_MARKET_CACHE["teams"])}


def _schedule_market_refresh(center: str) -> None:
    global _MARKET_REFRESHING
    if _MARKET_REFRESHING:
        return
    try:
        asyncio.create_task(_refresh_market(center))
    except RuntimeError:
        _MARKET_REFRESHING = False


async def _market_items(center: str, enabled: bool) -> dict[str, list]:
    if not enabled:
        return {"roles": list(_MARKET_CACHE["roles"]), "teams": list(_MARKET_CACHE["teams"])}
    cached = bool(_MARKET_CACHE["roles"] or _MARKET_CACHE["teams"])
    age = time.time() - float(_MARKET_CACHE.get("fetched_at") or 0)
    if _MARKET_CACHE["fetched_at"] and age < _MARKET_TTL:
        return {"roles": list(_MARKET_CACHE["roles"]), "teams": list(_MARKET_CACHE["teams"])}
    if cached and _MARKET_CACHE["fetched_at"]:
        _schedule_market_refresh(center)
        return {"roles": list(_MARKET_CACHE["roles"]), "teams": list(_MARKET_CACHE["teams"])}
    return await _refresh_market(center)


@router.get("/roles")
async def list_all(market: bool = True):
    harness = await get_harness()
    center = EXTENSION_URL.rstrip("/")
    market_data = await _market_items(center, market)
    installed = {"roles": _installed("role"), "teams": _installed("team")}
    default = _default_name(harness)
    for plural_key, rtype in (("roles", "role"), ("teams", "team")):
        names = {item["name"] for item in installed[plural_key]}
        for item in installed[plural_key]:
            item["is_default"] = item["name"] == default
        for item in market_data[plural_key]:
            item["installed"] = item.get("name") in names
    return ok(
        {
            "center_url": center,
            "default": default,
            "default_team": await _default_team(harness),
            "selected_teams": await _selected_teams(harness),
            "builtin": _builtin_agents(harness),
            "builtin_teams": _system_teams(),
            "installed": installed,
            "market": market_data,
        }
    )


@router.get("/roles/{rtype}/{name}")
async def detail(rtype: str, name: str):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    directory = _type_dir(rtype) / name
    if directory.is_dir() and _read_manifest(directory):
        manifest = _read_manifest(directory) or {}
        team_info = manifest.get("teamInfo") or None
        payload = {
            "name": name,
            "type": rtype,
            "builtin": False,
            "display_name": manifest.get("displayName") or name,
            "description": manifest.get("description") or "",
            "category": manifest.get("categoryId") or "other",
            "tags": manifest.get("tags") or [],
            "instructions": (
                str((team_info or {}).get("instructions") or "") if rtype == "team" else _prompt_of(directory)
            ),
            "tools": manifest.get("tools") or [],
            "team": team_info,
            "model": manifest.get("model") or "",
            "skills": manifest.get("skills") or [],
            "knowledge": manifest.get("knowledge") or [],
            "memory": bool(manifest.get("memory")),
            "temperature": manifest.get("temperature"),
            "effort": manifest.get("effort") or "",
            "avatar": manifest.get("avatar") or "",
            "color": manifest.get("color") or "",
        }
        if rtype == "team":
            payload["roster"] = _roster_meta(team_info, _role_meta(await get_harness()))
            payload["issues"] = _team_issues(await get_harness(), RoleBody(
                type="team",
                lead=str((team_info or {}).get("leadRoleId") or ""),
                members=[str(m) for m in ((team_info or {}).get("memberRoleIds") or [])],
                duties=dict((team_info or {}).get("duties") or {}),
                process=str((team_info or {}).get("process") or "auto"),
            ))
        return ok(payload)
    if rtype == "role":
        harness = await get_harness()
        for spec in harness.agents.list():
            if spec.get("name") == name and not str(spec.get("source") or "").startswith("role:"):
                return ok(
                    {
                        "name": name,
                        "type": "role",
                        "builtin": True,
                        "display_name": spec.get("title") or name,
                        "description": spec.get("description") or "",
                        "category": spec.get("kind") or "core",
                        "tags": [],
                        "instructions": spec.get("instructions") or "",
                        "tools": spec.get("tools") or [],
                        "team": None,
                        "model": spec.get("model") or "",
                        "skills": spec.get("skills") or [],
                        "knowledge": spec.get("knowledge") or [],
                        "memory": bool(spec.get("memory")),
                        "temperature": spec.get("temperature"),
                        "effort": spec.get("effort") or "",
                        "avatar": "",
                        "color": "",
                    }
                )
    if rtype == "team":
        for team in _system_teams():
            if team["name"] == name:
                return ok(
                    {
                        "name": name,
                        "type": "team",
                        "builtin": True,
                        "display_name": team["display_name"],
                        "description": team["description"],
                        "category": team["category"],
                        "tags": team.get("tags") or [],
                        "instructions": "",
                        "tools": [],
                        "team": team["team"],
                        "roster": _roster_meta(team["team"], _role_meta(await get_harness())),
                    }
                )
    return fail("资源不存在", 404)


def _prompt_for(body: RoleBody, rtype: str) -> str:
    return body.team_instructions if rtype == "team" else body.instructions


def _merged_body(existing: dict[str, Any], body: RoleBody) -> RoleBody:
    """Backfill fields an older client omitted instead of silently clearing them."""
    data = body.model_dump()
    team_info = existing.get("teamInfo") or {}
    if not data.get("model"):
        data["model"] = existing.get("model") or ""
    for key in ("skills", "knowledge"):
        if not data.get(key):
            data[key] = existing.get(key) or []
    for key in ("effort", "avatar", "color"):
        if not data.get(key):
            data[key] = existing.get(key) or ""
    if data.get("temperature") is None:
        data["temperature"] = existing.get("temperature")
    if existing.get("memory"):
        data["memory"] = True
    if body.type == "team":
        if not data.get("members"):
            data["members"] = [str(item) for item in (team_info.get("memberRoleIds") or [])]
        if not data.get("lead"):
            data["lead"] = str(team_info.get("leadRoleId") or "")
        if not data.get("duties"):
            data["duties"] = dict(team_info.get("duties") or {})
        if not data.get("process"):
            data["process"] = str(team_info.get("process") or "auto")
        if not data.get("team_instructions"):
            data["team_instructions"] = str(team_info.get("instructions") or "")
        for field, key in (
            ("team_skills", "skills"),
            ("team_tools", "tools"),
            ("team_knowledge", "knowledge"),
            ("success_criteria", "successCriteria"),
        ):
            if not data.get(field):
                data[field] = team_info.get(key) or []
    return RoleBody(**data)


@router.post("/roles/create")
async def create_role(body: RoleBody):
    harness = await get_harness()
    if body.type not in ("role", "team"):
        return fail("类型不合法", 400)
    name = (body.name or "").strip()
    if not NAME_RE.match(name):
        return fail("名称不合法（小写字母/数字/-/_）", 400)
    if body.type == "role" and name in RESERVED:
        return fail("该名称与内置角色冲突", 400)
    if (_type_dir(body.type) / name).exists():
        return fail("同名资源已存在", 409)
    if body.type == "team":
        issues = _team_issues(harness, body)
        if issues:
            return fail("；".join(issues), 400)
    manifest = _manifest_from(body, name)
    _write_package(body.type, name, manifest, _prompt_for(body, body.type))
    if body.type == "role":
        _register(harness, _type_dir("role") / name)
    registry.invalidate("roles")
    return ok(_entry(_type_dir(body.type) / name, manifest), "已创建")


@router.put("/roles/{rtype}/{name}")
async def update_role(rtype: str, name: str, body: RoleBody):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    directory = _type_dir(rtype) / name
    existing = _read_manifest(directory)
    if not directory.is_dir() or not existing:
        return fail("仅可编辑自建资源（内置角色只读，请先复制）", 400)
    body = _merged_body(existing, body)
    body.type = rtype
    harness = await get_harness()
    if rtype == "team":
        issues = _team_issues(harness, body)
        if issues:
            return fail("；".join(issues), 400)
    _snapshot_version(rtype, name)
    version = _bump_version(str(existing.get("version") or "1.0.0"))
    manifest = _manifest_from(body, name, tools=existing.get("tools"), version=version)
    _write_package(rtype, name, manifest, _prompt_for(body, rtype))
    if rtype == "role":
        _register(harness, directory)
    registry.invalidate("roles")
    return ok(_entry(directory, manifest), "已保存")


@router.post("/roles/clone")
async def clone_role(body: CloneBody):
    harness = await get_harness()
    rtype = body.type if body.type in ("role", "team") else "role"
    source = (body.source or "").strip()
    target = (body.to or f"{source}-copy").strip()
    if not NAME_RE.match(target) or (_type_dir(rtype) / target).exists():
        return fail("目标名称不可用", 409)
    if rtype == "role":
        spec = next((s for s in harness.agents.list() if s.get("name") == source), None)
        if not spec:
            return fail("源角色不存在", 404)
        if target in RESERVED:
            return fail("目标名称不可用", 409)
        manifest = {
            "name": target,
            "version": "1.0.0",
            "displayName": (body.to and target) or f"{spec.get('title') or source} 副本",
            "description": spec.get("description") or "",
            "categoryId": "other",
            "tags": [],
            "author": {"name": "user"},
            "tools": spec.get("tools") or list(DEFAULT_TOOLS),
            "model": spec.get("model") or "",
            "skills": spec.get("skills") or [],
            "knowledge": spec.get("knowledge") or [],
            "effort": spec.get("effort") or "",
        }
        if spec.get("temperature") is not None:
            manifest["temperature"] = spec.get("temperature")
        _write_package("role", target, manifest, spec.get("instructions") or "")
        _register(harness, _type_dir("role") / target)
    else:
        manifest = _read_manifest(_type_dir("team") / source)
        if not manifest:
            manifest = next((team for team in _system_teams() if team["name"] == source), None)
        if not manifest:
            return fail("源专家团不存在", 404)
        clone = json.loads(json.dumps(manifest))
        # Builtin system teams expose ``team``; installed manifests store ``teamInfo``.
        if "team" in clone and "teamInfo" not in clone:
            clone["teamInfo"] = clone.pop("team")
        for key in ("type", "builtin", "path"):
            clone.pop(key, None)
        clone["name"] = target
        clone["version"] = "1.0.0"
        clone["displayName"] = (body.to and target) or f"{manifest.get('displayName') or source} 副本"
        clone["author"] = {"name": "user"}
        _write_package("team", target, clone, str((clone.get("teamInfo") or {}).get("instructions") or ""))
    registry.invalidate("roles")
    return ok(_entry(_type_dir(rtype) / target, _read_manifest(_type_dir(rtype) / target) or {}), "已复制")


@router.get("/roles/{rtype}/{name}/references")
async def role_references(rtype: str, name: str):
    if rtype != "role" or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    refs: list[dict[str, Any]] = []
    for team in _system_teams() + _installed("team"):
        info = team.get("team") or {}
        lead = str(info.get("leadRoleId") or "")
        members = [str(item) for item in (info.get("memberRoleIds") or [])]
        if name == lead or name in members:
            refs.append(
                {
                    "name": team["name"],
                    "display_name": team.get("display_name") or team["name"],
                    "kind": "lead" if name == lead else "member",
                }
            )
    return ok({"role": name, "teams": refs})


@router.get("/roles/{rtype}/{name}/versions")
async def role_versions(rtype: str, name: str):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    return ok({"name": name, "type": rtype, "versions": _list_versions(rtype, name)})


@router.post("/roles/{rtype}/{name}/rollback")
async def role_rollback(rtype: str, name: str, body: RollbackBody):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    if not (_type_dir(rtype) / name).is_dir():
        return fail("资源不存在", 404)
    if not _restore_version(rtype, name, (body.version or "").strip()):
        return fail("版本不存在", 404)
    harness = await get_harness()
    if rtype == "role":
        _register(harness, _type_dir("role") / name)
    registry.invalidate("roles")
    manifest = _read_manifest(_type_dir(rtype) / name) or {}
    return ok(_entry(_type_dir(rtype) / name, manifest), "已回滚")


@router.post("/roles/{rtype}/{name}/try")
async def role_try(rtype: str, name: str):
    """Static dry-run: resolve a role/team and report what would run, no side effects."""
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    harness = await get_harness()
    meta = _role_meta(harness)
    directory = _type_dir(rtype) / name
    manifest = _read_manifest(directory)
    if manifest:
        if rtype == "role":
            tools = manifest.get("tools") or list(DEFAULT_TOOLS)
            return ok(
                {
                    "kind": "role",
                    "name": name,
                    "display_name": manifest.get("displayName") or name,
                    "model": manifest.get("model") or "",
                    "tools": [str(tool) for tool in tools],
                    "skills": manifest.get("skills") or [],
                    "knowledge": manifest.get("knowledge") or [],
                    "prompt_chars": len(_prompt_of(directory)),
                    "issues": [],
                    "summary": f"单角色执行 · {len(tools)} 个工具",
                }
            )
        team_info = manifest.get("teamInfo") or {}
        return ok(_team_preview(name, manifest.get("displayName") or name, team_info, meta, harness))
    if rtype == "role":
        spec = next((s for s in harness.agents.list() if s.get("name") == name), None)
        if not spec:
            return fail("资源不存在", 404)
        tools = spec.get("tools") or []
        return ok(
            {
                "kind": "role",
                "name": name,
                "display_name": spec.get("title") or name,
                "model": spec.get("model") or "",
                "tools": [str(tool) for tool in tools],
                "skills": spec.get("skills") or [],
                "knowledge": spec.get("knowledge") or [],
                "prompt_chars": len(spec.get("instructions") or ""),
                "issues": [],
                "summary": f"单角色执行 · {len(tools)} 个工具（内置）",
            }
        )
    team = next((item for item in _system_teams() if item["name"] == name), None)
    if not team:
        return fail("资源不存在", 404)
    return ok(_team_preview(name, team.get("display_name") or name, team.get("team") or {}, meta, harness))


def _team_preview(
    name: str, display_name: str, team_info: dict[str, Any], meta: dict[str, dict[str, Any]], harness
) -> dict[str, Any]:
    lead = str(team_info.get("leadRoleId") or "")
    members = [str(m) for m in (team_info.get("memberRoleIds") or [])]
    duties = team_info.get("duties") or {}
    roster = _roster_meta(team_info, meta)
    issues = _team_issues(
        harness,
        RoleBody(
            type="team",
            lead=lead,
            members=members,
            duties=dict(duties),
            process=str(team_info.get("process") or "auto"),
        ),
    )
    process = str(team_info.get("process") or "auto")
    return {
        "kind": "team",
        "name": name,
        "display_name": display_name,
        "lead": roster.get("lead"),
        "members": [
            {**member, "duty": duties.get(member.get("name"), "")}
            for member in roster.get("members", [])
        ],
        "process": process,
        "success_criteria": team_info.get("successCriteria") or [],
        "skills": team_info.get("skills") or [],
        "tools": team_info.get("tools") or [],
        "knowledge": team_info.get("knowledge") or [],
        "issues": issues,
        "summary": f"专家团 · {process} · {len(roster.get('members', []))} 位成员",
    }


@router.post("/roles/default")
async def set_default(body: DefaultBody):
    harness = await get_harness()
    name = (body.name or "").strip()
    names = {s.get("name") for s in harness.agents.list()}
    if name not in names:
        return fail("角色不存在", 404)
    harness.default_agent = name
    await harness.storage.set_setting("default_agent", name)
    return ok({"default": name}, "已设为默认角色")


class ExecutorBody(BaseModel):
    value: str = ""


def _team_names() -> set[str]:
    return {t["name"] for t in _system_teams()} | {e["name"] for e in _installed("team")}


@router.post("/roles/default-executor")
async def set_default_executor(body: ExecutorBody):
    """设置默认角色/默认团队（可同时存在，互不覆盖）；空/auto 清空两者。"""
    harness = await get_harness()
    value = (body.value or "").strip()
    if value in ("", "auto"):
        harness.default_agent = DEFAULT_AGENT
        await harness.storage.set_setting("default_agent", DEFAULT_AGENT)
        await harness.storage.set_setting("default_team", "")
        await harness.storage.set_setting("default_executor", "")
        return ok({"value": ""}, "默认执行者：自动")
    kind, _, name = value.partition(":")
    if kind == "role":
        if name not in {s.get("name") for s in harness.agents.list()}:
            return fail("角色不存在", 404)
        harness.default_agent = name
        await harness.storage.set_setting("default_agent", name)
        await harness.storage.set_setting("default_executor", f"role:{name}")
    elif kind == "team":
        if name not in _team_names():
            return fail("团队不存在", 404)
        await harness.storage.set_setting("default_team", name)
        await harness.storage.set_setting("default_executor", f"team:{name}")
    else:
        return fail("非法值", 400)
    return ok({"value": value}, "已设为默认")


class SelectedTeamsBody(BaseModel):
    teams: list[str] = []


@router.post("/roles/selected-teams")
async def set_selected_teams(body: SelectedTeamsBody):
    """保存“已选用团队”（角色中心多选，用于对话执行者二级菜单）。"""
    harness = await get_harness()
    valid = _team_names()
    teams: list[str] = []
    for name in body.teams:
        name = str(name or "").strip()
        if name in valid and name not in teams:
            teams.append(name)
    await harness.storage.set_setting("selected_teams", json.dumps(teams, ensure_ascii=False))
    return ok({"teams": teams}, "已保存选用团队")


class PickTeamBody(BaseModel):
    goal: str = ""
    provider: str = ""
    model: str = ""
    teams: list[str] = []


@router.post("/roles/pick-team")
async def pick_team(body: PickTeamBody):
    """智能选队：先判断任务复杂度，简单任务返回 single；需要协作时从给定团队里挑最合适的。"""
    harness = await get_harness()
    goal = (body.goal or "").strip()
    if not goal:
        return fail("请先输入任务内容", 400)
    pool = _system_teams() + _installed("team")
    wanted = {str(name or "").strip() for name in body.teams if str(name or "").strip()}
    candidates = [team for team in pool if team["name"] in wanted] if wanted else pool
    if not candidates:
        return fail("暂无可选团队", 404)
    lines = []
    for team in candidates:
        info = team.get("team") or {}
        members = info.get("memberRoleIds") or []
        lead = info.get("leadRoleId") or ""
        lines.append(
            f"- {team['name']}｜{team.get('display_name') or team['name']}｜{team.get('description') or ''}"
            f"｜团长:{lead} 成员:{','.join(members)}"
        )
    prompt = (
        "你是团队调度助手。请先判断用户任务是否简单：问候、闲聊、简单问答、单文件小改动等简单任务不需要团队协作。\n"
        "如果任务简单，只输出：{\"mode\":\"single\",\"reason\":\"一句话理由\"}。\n"
        "如果任务复杂、需要多人并行协作，从下列【可选团队】中选择最合适的一个，"
        "只输出：{\"mode\":\"team\",\"team\":\"团队名\",\"reason\":\"一句话理由\"}。\n"
        "团队必须从列表中选择，不得编造。\n\n可选团队：\n" + "\n".join(lines) + "\n\n用户任务：\n" + goal
    )
    provider, model = resolve(body.provider, body.model)
    try:
        text = await harness.gateway.complete_text(
            provider,
            model,
            [
                {"role": "system", "content": "You decide task complexity, then optionally pick the best team from the candidates."},
                {"role": "user", "content": prompt},
            ],
            thinking="off",
        )
    except Exception as exc:
        return fail(f"AI 判断暂不可用：{type(exc).__name__}", 502)
    mode, name, reason = "single", "", ""
    try:
        data = json.loads(text[text.find("{") : text.rfind("}") + 1])
        mode = str(data.get("mode") or "").strip().lower()
        name = str(data.get("team") or "").strip()
        reason = str(data.get("reason") or "").strip()[:200]
    except ValueError:
        mode, name = "single", ""
    if mode != "team":
        return ok({"mode": "single", "reason": reason or "该任务单 Agent 即可完成"})
    names = {team["name"] for team in candidates}
    by_display = {team.get("display_name"): team["name"] for team in candidates}
    if name not in names and name in by_display:
        name = by_display[name]
    if name not in names:
        return ok({"mode": "single", "reason": "模型未给出有效团队，按单 Agent 执行"})
    display = next((team.get("display_name") or team["name"] for team in candidates if team["name"] == name), name)
    return ok({"mode": "team", "team": name, "display_name": display, "reason": reason})


class SessionAgentBody(BaseModel):
    session_id: str
    agent: str = ""


@router.post("/roles/session-agent")
async def set_session_agent(body: SessionAgentBody):
    """为会话绑定/解绑执行角色（写 meta.agent，运行时会按此角色运行）。"""
    harness = await get_harness()
    session = await harness.storage.get_session(body.session_id)
    if not session:
        return fail("会话不存在", 404)
    try:
        meta = json.loads(session.get("meta") or "{}")
    except ValueError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    if body.agent:
        names = {spec.get("name") for spec in harness.agents.list()}
        if body.agent not in names:
            return fail("角色不存在", 404)
        meta["agent"] = body.agent
    else:
        meta.pop("agent", None)
    await harness.storage.update_session(body.session_id, meta=json.dumps(meta, ensure_ascii=False))
    return ok({"agent": body.agent})


@router.post("/roles/install")
async def install(body: InstallBody):
    if body.type not in ("role", "team"):
        return fail("类型不合法", 400)
    name = (body.name or "").strip()
    if not NAME_RE.match(name):
        return fail("名称不合法", 400)
    if body.type == "role" and name in RESERVED:
        return fail("该名称与内置角色冲突", 400)
    center = (body.center_url or EXTENSION_URL).rstrip("/")
    url = body.download_url or f"{center}/api/plugin-center/{PLURAL[body.type]}/{name}/download"
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False, follow_redirects=True) as client:
            resp = await client.get(url)
    except Exception as exc:
        return fail(f"下载失败: {exc}", 502)
    if resp.status_code != 200:
        return fail(f"下载失败: HTTP {resp.status_code}", 502)
    if len(resp.content) > PLUGIN_PACKAGE_MAX_BYTES:
        return fail("包超过大小限制", 400)
    try:
        manifest = _extract(body.type, name, resp.content)
    except ValueError as exc:
        return fail(str(exc), 400)
    if body.type == "role":
        _register(await get_harness(), _type_dir("role") / name)
    registry.invalidate("roles")
    return ok({"name": name, "type": body.type, "manifest": manifest}, "安装成功")


def _extract(rtype: str, name: str, data: bytes) -> dict[str, Any]:
    if data[:4] != b"PK\x03\x04":
        raise ValueError("不是有效的 zip 包")
    target = _type_dir(rtype) / name
    tmp = ROLES_DIR / "_tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for member in archive.namelist():
            clean = member.replace("\\", "/")
            if clean.startswith("/") or ".." in Path(clean).parts:
                raise ValueError("包内含非法路径")
        archive.extractall(tmp)
    manifests = list(tmp.rglob("plugin.json"))
    if not manifests:
        raise ValueError("包中缺少 plugin.json")
    root = manifests[0].parent
    try:
        manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("plugin.json 解析失败") from exc
    if str(manifest.get("name") or "") != name:
        raise ValueError("包内 name 与请求不一致")
    if target.exists():
        shutil.rmtree(target)
    shutil.move(str(root), str(target))
    shutil.rmtree(tmp, ignore_errors=True)
    return manifest


@router.delete("/roles/{rtype}/{name}")
async def uninstall(rtype: str, name: str, force: bool = False):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    target = _type_dir(rtype) / name
    if not target.is_dir():
        return fail("未安装", 404)
    if rtype == "role" and not force:
        references = [
            {"name": team["name"], "display_name": team.get("display_name") or team["name"]}
            for team in _system_teams() + _installed("team")
            if name in [
                str((team.get("team") or {}).get("leadRoleId") or ""),
                *[str(item) for item in ((team.get("team") or {}).get("memberRoleIds") or [])],
            ]
        ]
        if references:
            return fail(
                "该角色仍被专家团引用，请先调整这些专家团，或带 force=true 强制删除",
                409,
                {"references": references},
            )
    shutil.rmtree(target, ignore_errors=True)
    if rtype == "role":
        harness = await get_harness()
        harness.agents.unregister_source(f"role:{name}")
        if getattr(harness, "default_agent", None) == name:
            harness.default_agent = DEFAULT_AGENT
            await harness.storage.set_setting("default_agent", DEFAULT_AGENT)
    harness = await get_harness()
    if rtype == "team" and (await _default_team(harness)) == name:
        await harness.storage.set_setting("default_team", "")
        await harness.storage.set_setting("default_executor", "")
    registry.invalidate("roles")
    return ok({"name": name, "type": rtype}, "已卸载")


@router.post("/roles/{rtype}/{name}/publish")
async def publish(rtype: str, name: str):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    directory = _type_dir(rtype) / name
    if not directory.is_dir():
        return fail("未安装", 404)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(directory).as_posix())
    data = buffer.getvalue()
    sign = hmac.new(PLUGIN_CENTER_APP_KEY.encode("utf-8"), data, hashlib.sha256).hexdigest()
    url = f"{EXTENSION_URL.rstrip('/')}/api/publish/{rtype}"
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            resp = await client.post(
                url,
                content=data,
                headers={"X-Haoyuan-Sign": sign, "X-Haoyuan-Name": name, "Content-Type": "application/zip"},
            )
    except Exception as exc:
        return fail(f"发布失败: {exc}", 502)
    try:
        return resp.json()
    except ValueError:
        return fail(f"发布失败: HTTP {resp.status_code}", 502)
