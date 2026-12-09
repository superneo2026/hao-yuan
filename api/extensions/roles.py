# api/extensions/roles.py
"""角色 / 团队中心：从扩展中心拉取目录、下载安装到本地，并把角色注册为 Agent。

- GET    /api/roles                          市场目录 + 本地已安装
- POST   /api/roles/install                  下载并安装（角色/团队）
- DELETE /api/roles/{rtype}/{name}           卸载
- POST   /api/roles/{rtype}/{name}/publish   打包上传到扩展中心（待审核）
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import DATA_DIR, DEFAULT_AGENT, EXTENSION_URL, PLUGIN_CENTER_APP_KEY, PLUGIN_PACKAGE_MAX_BYTES, prefix
from configs.models import resolve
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


class RoleBody(BaseModel):
    type: str = "role"
    name: str = ""
    display_name: str = ""
    description: str = ""
    category: str = "other"
    tags: list[str] = []
    instructions: str = ""
    lead: str = ""
    members: list[str] = []


class DefaultBody(BaseModel):
    name: str


class CloneBody(BaseModel):
    source: str
    to: str = ""


def _manifest_from(body: RoleBody, name: str, tools: list[str] | None = None) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "name": name,
        "version": "1.0.0",
        "displayName": body.display_name or name,
        "description": body.description or "",
        "categoryId": body.category or "other",
        "tags": body.tags or [],
        "author": {"name": "user"},
    }
    if tools:
        manifest["tools"] = tools
    if body.type == "team":
        manifest["teamInfo"] = {"leadRoleId": body.lead or "", "memberRoleIds": body.members or []}
    return manifest


@router.get("/roles")
async def list_all():
    harness = await get_harness()
    center = EXTENSION_URL.rstrip("/")
    market: dict[str, list] = {"roles": [], "teams": []}
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            for plural in ("roles", "teams"):
                resp = await client.get(f"{center}/api/plugin-center/{plural}")
                if resp.status_code == 200:
                    market[plural] = (resp.json().get("data") or {}).get("items") or []
    except Exception:
        pass
    installed = {"roles": _installed("role"), "teams": _installed("team")}
    default = _default_name(harness)
    for plural_key, rtype in (("roles", "role"), ("teams", "team")):
        names = {item["name"] for item in installed[plural_key]}
        for item in installed[plural_key]:
            item["is_default"] = item["name"] == default
        for item in market[plural_key]:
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
            "market": market,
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
            "instructions": _prompt_of(directory),
            "tools": manifest.get("tools") or [],
            "team": team_info,
        }
        if rtype == "team":
            payload["roster"] = _roster_meta(team_info, _role_meta(await get_harness()))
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
    manifest = _manifest_from(body, name)
    _write_package(body.type, name, manifest, body.instructions or "")
    if body.type == "role":
        _register(harness, _type_dir("role") / name)
    return ok(_entry(_type_dir(body.type) / name, manifest), "已创建")


@router.put("/roles/{rtype}/{name}")
async def update_role(rtype: str, name: str, body: RoleBody):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    directory = _type_dir(rtype) / name
    if not directory.is_dir() or not _read_manifest(directory):
        return fail("仅可编辑自建资源（内置角色只读，请先复制）", 400)
    body.type = rtype
    manifest = _manifest_from(body, name, tools=(_read_manifest(directory) or {}).get("tools"))
    _write_package(rtype, name, manifest, body.instructions or "")
    if rtype == "role":
        _register(await get_harness(), directory)
    return ok(_entry(directory, manifest), "已保存")


@router.post("/roles/clone")
async def clone_role(body: CloneBody):
    harness = await get_harness()
    source = (body.source or "").strip()
    target = (body.to or f"{source}-copy").strip()
    spec = next((s for s in harness.agents.list() if s.get("name") == source), None)
    if not spec:
        return fail("源角色不存在", 404)
    if not NAME_RE.match(target) or target in RESERVED or (_type_dir("role") / target).exists():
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
    }
    _write_package("role", target, manifest, spec.get("instructions") or "")
    _register(harness, _type_dir("role") / target)
    return ok(_entry(_type_dir("role") / target, manifest), "已复制为我的角色")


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
async def uninstall(rtype: str, name: str):
    if rtype not in ("role", "team") or not NAME_RE.match(name):
        return fail("参数不合法", 400)
    target = _type_dir(rtype) / name
    if not target.is_dir():
        return fail("未安装", 404)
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
