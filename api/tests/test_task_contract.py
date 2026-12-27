from __future__ import annotations

from core.task_contract import allowed_tool_names, build_contract, research_depth


CASE_PROMPT = "帮我调研一下AI团队的技术，当前主流使用什么方法实现AI团队技术"


def test_case_prompt_is_quick_research_not_a_write_task():
    contract = build_contract(CASE_PROMPT, workspace=r"D:\Env")
    assert contract.intent == "research_brief"
    assert contract.tier == "T1"
    assert contract.deliverable == "reply_sources"
    assert contract.write_required is False
    assert contract.allow_write is False
    assert contract.allow_shell is False
    assert contract.allow_deploy is False
    assert contract.allow_workspace_scan is False
    assert contract.research_mode == "brief"
    assert contract.budgets["max_web_fetch"] <= 4
    assert contract.budgets["max_tool_calls"] <= 8
    assert "no_workspace_writes" in contract.acceptance
    assert contract.assumptions  # cheapest default is stated, not silently escalated


def test_case_prompt_tool_whitelist_forbids_writes_shell_and_deploy():
    contract = build_contract(CASE_PROMPT, workspace=r"D:\Env")
    names = allowed_tool_names(contract)
    assert names is not None
    assert "web_fetch" in names
    for forbidden in ("write_file", "edit_file", "apply_patch", "run_shell", "git", "task", "web_scaffold"):
        assert forbidden not in names


def test_research_depth_detection():
    assert research_depth("帮我调研一下AI团队的技术") == "brief"
    assert research_depth("深度调研AI团队的实现技术") == "deep"
    assert research_depth("帮我修复登录 bug") == ""


def test_explicit_depth_does_not_require_a_file_but_allows_more_budget():
    contract = build_contract("请深度调研 AI Agent 团队的编排方案，给出系统对比", workspace=r"D:\Env")
    assert contract.intent == "research_deep"
    assert contract.tier == "T2"
    assert contract.write_required is False
    assert contract.research_mode == "deep"
    assert contract.budgets["max_web_fetch"] > 4


def test_research_with_explicit_report_artifact_becomes_write_task(tmp_path):
    out = tmp_path / "ai-team.html"
    contract = build_contract(
        f"帮我深度调研 AI 团队技术，写一份调研报告并保存到 {out}",
        workspace=str(tmp_path),
    )
    assert contract.write_required is True
    assert contract.allow_write is True
    assert contract.research_mode == "deep"
    assert str(out) in contract.output_targets
    assert "deliverable_written" in contract.acceptance


def test_explicit_deploy_is_bounded_and_contract_gated(tmp_path):
    out = tmp_path / "site.html"
    contract = build_contract(
        f"做一个官网页面保存到 {out} 并部署上线",
        workspace=str(tmp_path),
    )
    assert contract.write_required is True
    assert contract.allow_deploy is True
    assert contract.deliverable == "deploy"
    assert "deploy_contract" in contract.acceptance


def test_plain_code_change_still_writes():
    for text in ("帮我实现登录功能", "修复登录 bug", "写个脚本", "分析这个项目并写一份报告"):
        contract = build_contract(text, workspace=r"D:\Env")
        assert contract.write_required is True, text
        assert contract.allow_write is True, text


def test_explicit_output_path_overrides_readonly_wording(tmp_path):
    out = tmp_path / "report.html"
    contract = build_contract(
        f"只做分析，不要修改代码，把评估报告导出到 {out}",
        workspace=str(tmp_path),
    )
    assert contract.write_required is True
    assert contract.allow_write is True


def test_workspace_inspection_is_read_only_not_unknown_scan_for_brief():
    contract = build_contract("介绍一下这个仓库的架构", workspace=r"D:\Env")
    assert contract.inspect is True
    assert contract.write_required is False
    assert contract.tier == "T1"
    names = allowed_tool_names(contract) or set()
    assert "read_file" in names and "list_dir" in names


def test_casual_chat_is_t0():
    contract = build_contract("你好", workspace=r"D:\Env")
    assert contract.intent == "chat"
    assert contract.tier == "T0"
    assert contract.write_required is False


def test_long_running_defaults_support_48h_tasks():
    from configs import configs

    assert configs.AGENT_MAX_RUN_SEC == 0
    assert configs.AGENT_MAX_TOTAL_STEPS == 0
    assert configs.RUN_MAX_PROMPT_TOKENS == 0
    assert configs.MAX_AUTO_ROLLOVER >= 50
    assert configs.SHELL_TIMEOUT_MAX >= 43200


def test_t3_full_build_budget_supports_large_deliverables():
    text = (
        "开发豪源独立站点讨论区，前端采用Vue3开发页面，后端参考项目代码风格，"
        "目录：D:\\Env\\out\\{时间戳}\\，仅允许写入唯一项目根目录；"
        "唯一性端口 20000-60999，写入 deploy-info.json，自测部署上线。"
    )
    contract = build_contract(text, workspace=r"D:\Env")
    assert contract.tier == "T3"
    # 0 = no fixed cap for valuable long-horizon builds (guards handle repetition).
    assert contract.budgets["max_tool_calls"] == 0
    assert contract.budgets["max_steps"] == 0
    assert contract.budgets["max_wall_sec"] == 0
    assert contract.budgets["max_prompt_tokens"] == 0


def test_server_path_deploy_task_is_not_a_readonly_host_probe():
    text = (
        "hao-yuan.net：haoyuan-site，豪源官网，服务器路径：D:\\Env\\git-299\\haoyuan-site，\n"
        "doc.hao-yuan.net：haoyuan-doc，豪源文档，服务器路径：D:\\Env\\git-299\\haoyuan-doc，\n\n"
        "豪源官网 菜单栏，加入：豪源文档 菜单项，点击后，在当前窗口进入豪源文档，\n"
        "完成后部署上线，提交代码到远程仓库"
    )
    contract = build_contract(text, workspace=r"D:\Env", host_probe=True)
    assert contract.intent == "code_change"
    assert contract.deliverable == "deploy"
    assert contract.write_required is True
    assert contract.allow_write is True
    assert contract.allow_deploy is True
    assert contract.budgets["max_tool_calls"] == 0
    names = allowed_tool_names(contract)
    assert names is None or "edit_file" in names


def test_explicit_change_on_server_is_not_a_readonly_host_probe():
    for text in ("在服务器上创建一个页面", "在服务器上部署这个项目"):
        contract = build_contract(text, workspace=r"D:\Env", host_probe=True)
        assert contract.intent == "code_change", text
        assert contract.allow_write is True, text
        assert contract.allow_deploy is (text.endswith("部署这个项目")), text


def test_optimize_and_change_wording_stays_a_write_task_not_readonly_inspect():
    text = (
        "还是改为在当前窗口打开，但是有一个问题，刚打开那1秒，看到：空白页面，"
        "但是有一些纯文字，是Vue3加载的过程出现的问题，1秒后才加载样式，用户体验不好，"
        "有优化方法吗，请优化"
    )
    contract = build_contract(text, workspace=r"D:\Env\git-299\haoyuan-site")
    assert contract.intent == "code_change"
    assert contract.write_required is True
    assert contract.allow_write is True
    assert contract.inspect is False
    assert contract.doc_mode is False
    assert contract.tier == "T3"
    assert contract.budgets["max_tool_calls"] == 0
    names = allowed_tool_names(contract)
    assert names is None or "edit_file" in names


def test_common_edit_phrasings_are_write_tasks():
    for text in (
        "把豪源文档菜单改为当前窗口打开并优化首屏加载",
        "改回当前窗口打开",
        "菜单栏加入豪源文档",
        "这个页面的首屏加载需要优化",
        "首页加载慢，请优化",
        "just optimize the landing page loading",
        "please improve the page layout",
    ):
        contract = build_contract(text, workspace=r"D:\Env\git-299\haoyuan-site")
        assert contract.intent == "code_change", text
        assert contract.allow_write is True, text
        names = allowed_tool_names(contract)
        assert names is None or "edit_file" in names, text


def test_how_to_questions_about_optimizing_stay_readonly():
    for text in (
        "有优化方法吗",
        "这个页面怎么优化",
        "如何优化页面加载速度？",
        "帮我看看有没有优化方法",
    ):
        contract = build_contract(text, workspace=r"D:\Env\git-299\haoyuan-site")
        assert contract.allow_write is False, text
        assert contract.write_required is False, text


def test_request_with_method_question_but_explicit_optimize_is_write_task():
    contract = build_contract("有优化方法吗，请优化", workspace=r"D:\Env\git-299\haoyuan-site")
    assert contract.intent == "code_change"
    assert contract.allow_write is True


def test_reference_readonly_repo_does_not_disable_task_writes():
    text = (
        "开发豪源官网：\n"
        "- 产品仓库（只读参考）：D:\\Env\\git-299\\hao-yuan；禁止写入、提交、切换分支或启停其中服务。\n"
        "- 唯一根目录：D:\\Env\\test\\haoyuan-test\\{年-月-日}\\site\\{时间戳}\\\n"
        "- 仅允许写入唯一项目根目录；产品仓库只读。\n"
        "- 前端目录 web，Vue3，无后端，纯静态。竞品对比、性能数据页面完整。\n"
        "- 自测并部署后告知访问链接。"
    )
    contract = build_contract(text, workspace=r"D:\Env")
    assert contract.intent == "code_change"
    assert contract.write_required is True
    assert contract.allow_write is True
    assert contract.allow_shell is True
    assert contract.allow_deploy is True
    assert contract.doc_mode is False
    assert contract.casual is False


def test_keyword_only_write_hint_downgrades_to_safe_chat():
    contract = build_contract("现在开发软件赚钱吗", workspace=r"D:\Env")
    assert contract.intent == "chat"
    assert contract.tier == "T0"
    assert contract.casual is True
    assert contract.write_required is False
    assert contract.allow_write is False
    assert contract.allow_shell is False
    assert contract.allow_workspace_scan is False
    names = allowed_tool_names(contract) or set()
    for forbidden in ("write_file", "edit_file", "run_shell", "git", "list_dir", "project_scan"):
        assert forbidden not in names, forbidden


def test_advice_question_never_scans_or_writes_workspace():
    text = "AI时代，我适合开发什么软件产品，获得第一桶金"
    contract = build_contract(text, workspace=r"D:\Env")
    assert contract.intent == "chat"
    assert contract.tier == "T0"
    assert contract.casual is True
    assert contract.write_required is False
    assert contract.allow_write is False
    assert contract.allow_shell is False
    assert contract.allow_workspace_scan is False
    names = allowed_tool_names(contract) or set()
    for forbidden in ("write_file", "edit_file", "run_shell", "git", "list_dir", "project_scan"):
        assert forbidden not in names, forbidden
    assert "web_fetch" in names
