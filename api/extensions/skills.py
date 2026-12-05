from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel

from configs.configs import AI_SKILLS_DIR, prefix
from core.harness import get_harness
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["skills"])

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_SKILL_BYTES = 512 * 1024


class SkillBody(BaseModel):
    name: str = ""
    title: str = ""
    description: str = ""
    kinds: list[str] = ["*"]
    triggers: list[str] = []
    body: str = ""
    source: str = ""


class SkillToggleBody(BaseModel):
    enabled: bool = True


@router.get("/skills")
async def list_skills():
    harness = await get_harness()
    # 重新读取磁盘，保证 AI 构建器写入的新技能无需重启即可出现。
    harness.skills.load_all()
    return ok(harness.skills.list())


@router.get("/skills/{name}")
async def get_skill(name: str):
    harness = await get_harness()
    skill = harness.skills.get(name)
    if not skill:
        return fail("skill not found", 404)
    return ok(skill.to_dict(include_body=True))


@router.post("/skills")
async def create_skill(body: SkillBody):
    harness = await get_harness()
    try:
        result = harness.skills.save(
            body.name, body.title, body.description, body.kinds, body.triggers, body.body, body.source
        )
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result)


@router.post("/skills/upload")
async def upload_skill(file: UploadFile = File(...)):
    filename = Path(file.filename or "").name
    if not filename.lower().endswith(".md"):
        return fail("请上传 .md 格式的技能文件", 400)
    stem = Path(filename).stem
    if not SKILL_NAME_RE.match(stem):
        return fail("技能文件名必须是小写字母/数字/-/_，且以字母或数字开头", 400)
    data = await file.read(MAX_SKILL_BYTES + 1)
    if not data:
        return fail("上传文件为空", 400)
    if len(data) > MAX_SKILL_BYTES:
        return fail("技能文件超过大小限制（512KB）", 400)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return fail("技能文件必须是 UTF-8 编码", 400)
    AI_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    target = AI_SKILLS_DIR / f"{stem}.md"
    try:
        target.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        return fail(f"保存技能失败: {exc}", 500)
    harness = await get_harness()
    harness.skills.load_all()
    skill = harness.skills.find_by_path(target)
    if skill is None:
        try:
            target.unlink()
        except OSError:
            pass
        return fail("技能文件缺少有效的 front-matter（至少需要 name/title）", 400)
    return ok(skill.to_dict(include_body=True), "技能已上传")


@router.put("/skills/{name}")
async def update_skill(name: str, body: SkillBody):
    harness = await get_harness()
    try:
        result = harness.skills.save(
            name, body.title, body.description, body.kinds, body.triggers, body.body, body.source
        )
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result)


@router.post("/skills/{name}/toggle")
async def toggle_skill(name: str, body: SkillToggleBody):
    harness = await get_harness()
    try:
        result = harness.skills.set_enabled(name, body.enabled)
    except ValueError as exc:
        return fail(str(exc), 404)
    return ok(result, "技能已启用" if body.enabled else "技能已停用")


@router.delete("/skills/{name}")
async def delete_skill(name: str):
    harness = await get_harness()
    try:
        deleted = harness.skills.delete(name)
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok({"deleted": deleted})
