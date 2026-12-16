from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from core import requirements
from core.runtime import curate_skills, extract_output_targets, relevant_skills
from harness.skills import SkillLibrary

API_DIR = Path(__file__).resolve().parent.parent
PLUGINS = API_DIR / "plugins"

SITE_PROMPT_TEMPLATE = (
    "你是资深全栈工程师。请在唯一根目录 {root} 内从零完成下面的项目。\n"
    "硬性约束：\n"
    "- 所有源码、依赖、构建产物、截图、日志、数据库与部署配置只能写入 {root} 内；"
    "严禁写入 C:\\Env\\git\\hao-yuan 仓库（仅可只读参考其源码）。\n"
    "- 部署完成后把最终 PID、端口、URL、路径写入 deploy-info.json。\n"
    "项目规格：\n豪源官网\n"
    "- Vue3 前端目录 web，无后端纯静态；白色背景；内容完整：Hero、产品能力、三端体验、"
    "产品实景、性能数据、竞品对比、快速开始/下载、FAQ、页脚。\n"
)


def _full_library() -> SkillLibrary:
    lib = SkillLibrary(API_DIR / "skills")
    lib.add_dir(PLUGINS / "coding" / "skills", "coding")
    lib.add_dir(PLUGINS / "web-delivery" / "skills", "web-delivery")
    lib.add_dir(PLUGINS / "community-kit" / "skills", "community-kit")
    lib.add_dir(PLUGINS / "realtime-voice" / "skills", "realtime-voice")
    return lib


def test_readonly_repo_reference_is_not_an_output_target(tmp_path):
    prompt = SITE_PROMPT_TEMPLATE.format(root=str(tmp_path))
    targets = extract_output_targets(prompt, str(tmp_path))
    normalized = [t.replace("/", "\\").lower() for t in targets]
    assert str(tmp_path).replace("/", "\\").lower() in normalized
    assert all("hao-yuan" not in item or str(tmp_path).replace("/", "\\").lower() in item for item in normalized)
    assert all(not item.startswith("c:\\env\\git\\hao-yuan") for item in normalized)


def test_requirement_gate_accepts_real_project_not_readonly_repo(tmp_path):
    prompt = SITE_PROMPT_TEMPLATE.format(root=str(tmp_path))
    web = tmp_path / "web"
    (web / "src").mkdir(parents=True)
    (web / "package.json").write_text("{}", encoding="utf-8")
    (web / "vite.config.js").write_text("export default {}", encoding="utf-8")
    (web / "src" / "App.vue").write_text("<template><main>Hero 竞品对比 FAQ</main></template>", encoding="utf-8")
    (tmp_path / "deploy-info.json").write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:24080/",
                "host": "127.0.0.1",
                "port": 24080,
                "pid": 1234,
                "start_command": "node server.mjs",
            }
        ),
        encoding="utf-8",
    )
    reqs = requirements.extract_requirements(prompt, str(tmp_path))
    state = {
        "output_targets": extract_output_targets(prompt, str(tmp_path)),
        "written_paths": [
            str(web / "package.json"),
            str(web / "vite.config.js"),
            str(web / "src" / "App.vue"),
            str(tmp_path / "deploy-info.json"),
        ],
    }
    roots = requirements.infer_project_roots(state, str(tmp_path))
    assert str(tmp_path) in roots
    assert all("hao-yuan" not in root.lower() for root in roots)
    issues = requirements.requirement_issues(reqs, state, str(tmp_path), deploy_verified=True, deploy_problems=[])
    assert issues == []


def test_infer_project_roots_never_returns_drive_root(tmp_path):
    state = {"output_targets": ["C:\\Env\\git\\hao-yuan"], "written_paths": []}
    roots = requirements.infer_project_roots(state, str(tmp_path))
    assert roots == []


def test_feature_coverage_accepts_nav_labels_and_router_links(tmp_path):
    prompt = (
        "你开发豪源的独立站点讨论区，前端采用Vue3。\n"
        "豪源竞品对标：Open Code，Claude Code。豪源当前有桌面端、Web端、终端，支持3端维护更新。\n"
        "项目路径写入 deploy-info.json。"
    )
    reqs = requirements.extract_requirements(prompt, str(tmp_path))
    project = tmp_path / "disc"
    (project / "web" / "src").mkdir(parents=True)
    (project / "web" / "src" / "App.vue").write_text(
        "<template><nav>"
        '<router-link to="/products"><span>竞品观察</span></router-link>'
        '<router-link to="/releases">更新日志</router-link>'
        "</nav><main></main></template>",
        encoding="utf-8",
    )
    assert requirements.feature_coverage_issues(reqs, [str(project)]) == []

    project2 = tmp_path / "disc2"
    (project2 / "src").mkdir(parents=True)
    (project2 / "src" / "nav.js").write_text(
        "export const nav = [{ label: '竞品观察', to: '/products' }, { title: '更新日志', to: '/releases' }]\n",
        encoding="utf-8",
    )
    assert requirements.feature_coverage_issues(reqs, [str(project2)]) == []


def test_curate_skills_keeps_delivery_kits():
    class _Skill:
        def __init__(self, name):
            self.name = name

    delivered = curate_skills(
        [_Skill("web-app-vue"), _Skill("web-delivery-kit"), _Skill("dev-loop")], "豪源官网"
    )
    assert [s.name for s in delivered] == ["web-app-vue", "web-delivery-kit"]

    community = curate_skills(
        [_Skill("web-app-vue"), _Skill("fullstack-community-kit"), _Skill("link-integrity")],
        "豪源讨论区",
    )
    assert [s.name for s in community] == ["web-app-vue", "fullstack-community-kit"]

    realtime = curate_skills(
        [_Skill("web-realtime-app"), _Skill("realtime-voice-kit"), _Skill("web-app-vue")],
        "实时对话",
    )
    assert [s.name for s in realtime] == ["web-realtime-app", "realtime-voice-kit"]


def test_skill_match_surfaces_domain_kits():
    lib = _full_library()
    website = [s.name for s in lib.match("dev", "开发豪源官网：前端目录 web，Vue3，纯静态，白色背景，美观大气")[0]]
    assert "web-delivery-kit" in website
    discussion = [s.name for s in lib.match("dev", "开发豪源独立站点讨论区：发帖、回复、列表、详情、搜索与基础治理")[0]]
    assert "fullstack-community-kit" in discussion
    realtime = [s.name for s in lib.match("dev", "开发豪源实时对话：ASR 用 iic/SenseVoiceSmall，TTS 用 Edge-TTS，CPU 唤醒词")[0]]
    assert "realtime-voice-kit" in realtime


def test_skill_match_still_picks_web_kit_after_curation():
    lib = _full_library()
    prompt = "开发豪源官网：前端目录 web，Vue3，无后端纯静态；白色背景，美观大气；内容完整：Hero、产品能力、FAQ"
    matched, _how = lib.match("dev", prompt)
    curated = curate_skills(relevant_skills(matched, prompt), prompt)
    names = [s.name for s in curated]
    assert "web-app-vue" in names and "web-delivery-kit" in names


def test_community_kit_accepts_general_category_slug(tmp_path, monkeypatch):
    source = PLUGINS / "community-kit" / "templates" / "backend" / "app.py"
    spec = importlib.util.spec_from_file_location("haoyuan_community_kit_slug_app", source)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    from fastapi.testclient import TestClient

    db_path = tmp_path / "community.db"
    client = TestClient(module.create_app(str(db_path), "test-secret"))
    assert client.post("/api/auth/register", json={"username": "bob", "password": "secret1"}).status_code == 200
    token = client.post("/api/auth/login", json={"username": "bob", "password": "secret1"}).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/posts",
        json={"title": "评测帖子", "content": "内容", "category_slug": "general", "tags": ["评测"]},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    assert created.json()["data"]["id"]
    fallback = client.post(
        "/api/posts",
        json={"title": "未知分类帖子", "content": "内容", "category_slug": "not-a-real-category"},
        headers=headers,
    )
    assert fallback.status_code == 200, fallback.text
    assert client.get("/api/posts", params={"q": "评测"}).status_code == 200
