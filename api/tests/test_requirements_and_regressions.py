from __future__ import annotations

import asyncio
import json

from core import delivery, requirements
from core.contracts import ToolContext
from tools import browser_probe, dev

SITE_PROMPT = (
    "开发豪源官网：前端目录 web，Vue3，无后端，纯静态。\n"
    "- 内容完整：Hero、产品能力、三端体验、产品实景、性能数据、竞品对比、快速开始/下载、FAQ、页脚。\n"
    "唯一性端口：20000-60999；启动后把端口、PID、URL、项目路径写入 deploy-info.json。"
)

DISCUSSION_PROMPT = (
    "你开发豪源的独立站点讨论区，前端采用Vue3。\n"
    "豪源竞品对标：Open Code，Claude Code。豪源当前有桌面端、Web端、终端，支持3端维护更新。\n"
    "项目路径写入 deploy-info.json，端口 20000-60999。"
)


def _write_bom(path, data):
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(data, ensure_ascii=False).encode("utf-8"))


def test_delivery_reads_deploy_info_with_utf8_bom(tmp_path):
    project = tmp_path / "site"
    project.mkdir()
    _write_bom(
        project / "deploy-info.json",
        {"url": "http://127.0.0.1:33707/", "host": "127.0.0.1", "port": 33707, "pid": 31484},
    )
    result = delivery.resolve_delivery([], str(tmp_path), [str(project)], probe=False)
    access = result["access"]
    assert access["deploy_url"] == "http://127.0.0.1:33707/"
    assert access["port"] == 33707
    assert access["source"] == "deploy-info.json"


def test_requirements_extracts_site_constraints_and_sections():
    reqs = requirements.extract_requirements(SITE_PROMPT, r"D:\Env")
    assert reqs["frontend_dir"] == "web"
    assert reqs["requires_deploy_info"] is True
    assert reqs["port_range"] == [20000, 60999]
    assert "Hero" in reqs["sections"] and "FAQ" in reqs["sections"]
    contract = requirements.render_contract(reqs)
    assert "Frontend directory is `web`" in contract
    assert "deploy-info.json" in contract
    groups = requirements.section_requirements(reqs["sections"], reqs["content_groups"])
    assert any("Hero" in item for item in groups)
    assert any("竞品" in item for item in groups)
    assert not any("pricing" in item.lower() for item in groups)


def test_requirement_issues_flags_missing_frontend_dir_and_deploy_info(tmp_path):
    reqs = requirements.extract_requirements(SITE_PROMPT, str(tmp_path))
    project = tmp_path / "site" / "case"
    project.mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    (project / "src").mkdir()
    (project / "src" / "App.vue").write_text("<template><div/></template>", encoding="utf-8")
    state = {
        "written_paths": [str(project / "package.json"), str(project / "src" / "App.vue")],
        "output_targets": [],
    }
    issues = requirements.requirement_issues(reqs, state, str(tmp_path))
    joined = " | ".join(issues)
    assert "frontend directory `web`" in joined
    assert "deploy-info.json is required" in joined


def test_requirement_issues_accepts_web_dir_and_valid_deploy_info(tmp_path):
    reqs = requirements.extract_requirements(SITE_PROMPT, str(tmp_path))
    project = tmp_path / "site" / "case"
    web = project / "web"
    (web / "src").mkdir(parents=True)
    (web / "package.json").write_text("{}", encoding="utf-8")
    (web / "vite.config.js").write_text("export default {}", encoding="utf-8")
    (web / "src" / "App.vue").write_text("<template><div/></template>", encoding="utf-8")
    (project / "deploy-info.json").write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:34567/",
                "host": "127.0.0.1",
                "port": 34567,
                "pid": 1234,
                "start_command": "python server.py",
            }
        ),
        encoding="utf-8",
    )
    state = {
        "written_paths": [
            str(web / "package.json"),
            str(web / "vite.config.js"),
            str(web / "src" / "App.vue"),
        ],
        "output_targets": [],
    }
    issues = requirements.requirement_issues(
        reqs, state, str(tmp_path), deploy_verified=True, deploy_problems=[]
    )
    assert issues == []


def test_feature_coverage_flags_missing_discussion_updates_and_competitors(tmp_path):
    reqs = requirements.extract_requirements(DISCUSSION_PROMPT, str(tmp_path))
    project = tmp_path / "disc" / "case"
    web_src = project / "web" / "src"
    views = web_src / "views"
    views.mkdir(parents=True)
    (views / "HomeView.vue").write_text(
        "<template><section><p>这里讨论竞品对标</p></section></template>", encoding="utf-8"
    )
    issues = requirements.feature_coverage_issues(reqs, [str(project)])
    joined = " | ".join(issues)
    assert "竞品" in joined
    assert "更新" in joined
    (views / "UpdatesView.vue").write_text("<template><h1>更新日志</h1></template>", encoding="utf-8")
    (views / "CompetitorsView.vue").write_text("<template><h1>竞品对比</h1></template>", encoding="utf-8")
    assert requirements.feature_coverage_issues(reqs, [str(project)]) == []


def test_curate_skills_prefers_realtime_blueprint():
    from core import runtime as runtime_mod

    class _Skill:
        def __init__(self, name):
            self.name = name

    skills = [_Skill("web-app-vue"), _Skill("web-realtime-app"), _Skill("web-delivery")]
    curated = runtime_mod.curate_skills(skills, "实时对话")
    assert [item.name for item in curated] == ["web-realtime-app"]
    curated_site = runtime_mod.curate_skills(
        [_Skill("web-app-vue"), _Skill("web-delivery")], "官网"
    )
    assert [item.name for item in curated_site] == ["web-app-vue", "web-delivery"]


def test_web_audit_flags_critical_layout_class_mismatch(tmp_path):
    src = tmp_path / "src"
    (src / "views").mkdir(parents=True)
    (src / "styles").mkdir(parents=True)
    (tmp_path / "index.html").write_text(
        "<!doctype html><html><head><meta name='viewport' content='width=device-width'>"
        "<link rel='stylesheet' href='/src/styles/main.css'><title>t</title></head>"
        "<body><div id='app'></div><script type='module' src='/src/main.js'></script></body></html>",
        encoding="utf-8",
    )
    (src / "views" / "HomeView.vue").write_text(
        "<template><div class=\"shell\"><aside class=\"sidebar\"></aside><main></main></div></template>",
        encoding="utf-8",
    )
    (src / "styles" / "main.css").write_text(
        ".cockpit { display: grid; grid-template-columns: 264px minmax(0,1fr) 360px; height: 100dvh; }\n"
        ".sidebar { display: flex; flex-direction: column; }\n",
        encoding="utf-8",
    )
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path))
    report = dev.web_audit(ctx, {"path": "index.html"})
    assert "CRITICAL layout class mismatch" in report
    assert ".cockpit" in report and ".shell" in report and "HomeView.vue" in report
    (src / "views" / "HomeView.vue").write_text(
        "<template><div class=\"cockpit\"><aside class=\"sidebar\"></aside><main></main></div></template>",
        encoding="utf-8",
    )
    fixed = dev.web_audit(ctx, {"path": "index.html"})
    assert "CRITICAL layout class mismatch" not in fixed


def test_web_audit_does_not_false_positive_site_wrapper(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (tmp_path / "index.html").write_text(
        "<!doctype html><html><head><meta name='viewport' content='width=device-width'>"
        "<link rel='stylesheet' href='/src/main.css'><title>t</title></head>"
        "<body><header><nav>nav</nav></header><main><h1>t</h1><section>body</section></main></body></html>",
        encoding="utf-8",
    )
    (src / "App.vue").write_text('<template><div class="app-shell"><router-view /></div></template>', encoding="utf-8")
    (src / "main.css").write_text(".section-header--center { text-align: center; display: flex; }\n", encoding="utf-8")
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path))
    report = dev.web_audit(ctx, {"path": "index.html"})
    assert "CRITICAL layout class mismatch" not in report


def test_browser_probe_summarizes_layout_warnings():
    probe = {
        "visible_chars": 400,
        "root_chars": 400,
        "overflow_x": 0,
        "layout_warnings": [
            {
                "type": "sidebar_full_width",
                "selector": "aside.sidebar",
                "width": 1440,
                "viewport_width": 1440,
                "detail": "sidebar spans almost full width",
            }
        ],
    }
    issues = browser_probe.summarize_issues(probe)
    joined = " | ".join(issues)
    assert "layout anomaly" in joined
    assert "aside.sidebar" in joined
    assert "cockpit" in joined.lower()


def test_requirement_advisory_flags_missing_deploy_info(tmp_path):
    from core.harness import harness_instance

    project = tmp_path / "real-time" / "case"
    backend = project / "backend"
    backend.mkdir(parents=True)
    (backend / "main.py").write_text("print('ok')\n", encoding="utf-8")
    state = {
        "user_text": SITE_PROMPT,
        "written_paths": [str(backend / "main.py")],
        "output_targets": [],
        "shell_calls": [],
    }
    session = {"id": "s_req", "workspace": str(tmp_path)}
    issues = asyncio.run(harness_instance().runtime._requirement_advisory(session, state))
    joined = " | ".join(issues)
    assert "frontend directory `web`" in joined
    assert "deploy-info.json is required" in joined


def test_tool_budget_spent_detects_exhausted_contract():
    from core.harness import harness_instance

    runtime = harness_instance().runtime
    state = {
        "tool_calls": 140,
        "contract": {"allow_write": True, "budgets": {"max_tool_calls": 140}},
    }
    assert runtime._tool_budget_spent(state) is True
    state["tool_calls"] = 139
    assert runtime._tool_budget_spent(state) is False
    state["contract"] = {"allow_write": True, "budgets": {"max_tool_calls": 360}}
    state["tool_calls"] = 140
    assert runtime._tool_budget_spent(state) is False
    # 0 = unlimited (T3 long-horizon tasks).
    state["contract"] = {"allow_write": True, "budgets": {"max_tool_calls": 0}}
    state["tool_calls"] = 5000
    assert runtime._tool_budget_spent(state) is False


def test_requirement_advisory_skips_read_only_contracts(tmp_path):
    from core.harness import harness_instance

    state = {
        "user_text": SITE_PROMPT,
        "written_paths": [],
        "output_targets": [],
        "shell_calls": [],
        "contract": {"allow_write": False, "intent": "answer"},
    }
    session = {"id": "s_readonly", "workspace": str(tmp_path)}
    issues = asyncio.run(harness_instance().runtime._requirement_advisory(session, state))
    assert issues == []


def test_web_audit_advisory_uses_explicit_prompt_sections(client, tmp_path):
    from core.harness import harness_instance

    project = tmp_path / "site"
    project.mkdir()
    (project / "index.html").write_text(
        '<!doctype html><html lang="zh-CN"><head><meta name="viewport" content="width=device-width">'
        "<title>豪源</title></head><body><header><nav>导航</nav></header><main><h1>豪源</h1>"
        "<section>Hero 首屏 产品能力 三端体验 产品实景 性能数据 竞品对比 快速开始 下载 FAQ 页脚</section>"
        "</main></body></html>",
        encoding="utf-8",
    )
    session = {"id": "s_sections", "workspace": str(tmp_path)}
    state = {
        "user_text": SITE_PROMPT,
        "output_targets": [str(project / "index.html")],
        "written_paths": [str(project / "index.html")],
        "reference_paths": [],
        "web_audit_nudged": False,
        "requirements": requirements.extract_requirements(SITE_PROMPT, str(tmp_path)),
    }
    issues = harness_instance().runtime._web_audit_advisory(session, state)
    joined = " | ".join(issues)
    assert "关于/about" not in joined
    assert "联系/contact" not in joined


def test_web_audit_advisory_surfaces_critical_layout_issue_even_with_high_score(client, tmp_path):
    from core.harness import harness_instance

    project = tmp_path / "app"
    (project / "src" / "views").mkdir(parents=True)
    (project / "src" / "styles").mkdir(parents=True)
    (project / "index.html").write_text(
        "<!doctype html><html><head><meta name='viewport' content='width=device-width'>"
        "<link rel='stylesheet' href='/src/styles/main.css'><title>app</title></head>"
        "<body><header><nav>nav</nav></header><main><h1>App</h1><section>content</section>"
        "<div id='app'></div></main></body></html>",
        encoding="utf-8",
    )
    (project / "src" / "views" / "HomeView.vue").write_text(
        "<template><div class=\"shell\"><aside class=\"sidebar\"></aside><main></main></div></template>",
        encoding="utf-8",
    )
    (project / "src" / "styles" / "main.css").write_text(
        ".cockpit { display: grid; grid-template-columns: 264px minmax(0,1fr) 360px; }\n"
        ".sidebar { width: 100%; }\n",
        encoding="utf-8",
    )
    session = {"id": "s_layout", "workspace": str(tmp_path)}
    state = {
        "user_text": "????????",
        "output_targets": [str(project)],
        "written_paths": [str(project / "index.html")],
        "reference_paths": [],
        "web_audit_nudged": False,
    }
    issues = harness_instance().runtime._web_audit_advisory(session, state)
    joined = " | ".join(issues)
    assert "CRITICAL layout class mismatch" in joined
    assert ".cockpit" in joined and ".shell" in joined
