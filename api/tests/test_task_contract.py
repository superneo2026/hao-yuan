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
