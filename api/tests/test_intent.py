from __future__ import annotations

import json

from core.runtime import (
    AgentRuntime,
    detect_kind,
    has_explicit_work_evidence,
    is_casual_chat,
    is_data_query,
    is_information_request,
    is_question,
    is_smalltalk,
    needs_write,
    read_only_requested,
)


class _DummyAgent:
    instructions = ""


class _GeneralAgent:
    instructions = ""
    kind = "general"
    tools = ["system_info", "calculator", "now", "echo", "web_fetch"]


class _Tools:
    def __init__(self, names):
        self._names = set(names)

    def get(self, name):
        return object() if name in self._names else None



def test_greetings_are_smalltalk():
    for text in (
        "你好",
        "你好吗",
        "你你好吗",
        "您好吗",
        "最近怎么样",
        "在吗",
        "谢谢",
        "hi",
        "hello",
        "how are you",
    ):
        assert is_smalltalk(text), text
        assert is_casual_chat(text), text
        assert is_question(text), text
        assert not needs_write(text, False, "dev", True), text


def test_casual_messages_are_not_tasks():
    for text in (
        "今天天气不错",
        "你吃饭了吗",
        "讲个笑话",
        "谢谢你的帮助",
        "1+1 等于几",
        "什么是依赖注入",
        "???",
    ):
        assert is_casual_chat(text), text
        assert not needs_write(text, False, "dev", True), text


def test_non_technical_personal_consultations_are_casual():
    for text in (
        "我是一个程序员，我要在2027年，实现个人财务自由",
        "我要在2027年实现个人财务自由",
        "作为程序员如何实现财务自由",
        "你觉得我2027年能实现财务自由吗",
        "如何改变世界",
        "帮我规划一下职业发展",
        "你觉得这个方案合理吗",
        "AI时代，我适合开发什么软件产品，获得第一桶金",
        "作为程序员，我适合做什么副业",
        "现在开发什么软件产品比较赚钱",
    ):
        assert is_casual_chat(text), text
        assert not is_information_request(text), text
        assert not needs_write(text, False, "dev", True), text


def test_explicit_work_evidence_requires_concrete_target():
    for text in (
        "AI时代，我适合开发什么软件产品，获得第一桶金",
        "现在开发软件赚钱吗",
        "我想开发一个 APP",
    ):
        assert not has_explicit_work_evidence(text), text
    for text in (
        "帮我实现登录功能",
        "修复登录 bug",
        "写个脚本",
        "优化一下这个函数",
        "做个页面",
        "在 D:\\work\\app 实现登录接口",
        "分析这个项目并写一份报告",
    ):
        assert has_explicit_work_evidence(text), text


def test_technical_implementation_requests_stay_work():
    for text in (
        "帮我实现登录功能",
        "在 D:\\work\\app 实现登录接口",
        "修复登录 bug",
        "帮我写一个财务自由规划文档保存到 D:\\note\\plan.md",
        "帮我开发一个记账软件",
        "写个脚本",
        "做个页面",
    ):
        assert not is_casual_chat(text), text
        assert needs_write(text, False, "dev", True), text


def test_work_requests_are_not_casual():
    for text in (
        "你好，帮我修复登录 bug",
        "修复测试失败",
        "重构 app.js",
        "介绍一下这个仓库的架构",
        "跑一下测试",
        "写个脚本",
        "看看 src/main.py",
        "继续执行下一步",
        "改一下",
        "调整一下",
        "删掉这段",
        "做个页面",
    ):
        assert not is_casual_chat(text), text


def test_data_queries_are_tasks_not_chat():
    for text in (
        "假设投入资金是10万港币，对于港股，如果没有早上10点卖出，下午4点买入小米，过去2026的交易日，盈利多少还是亏损多少",
        "那对于2026年11月的交易情况呢",
        "小米现在股价多少",
        "帮我计算这个月的收益率",
        "回测一下这个策略的年化收益",
        "what is the current share price of Xiaomi",
    ):
        assert is_data_query(text), text
        assert not is_casual_chat(text), text
        assert not needs_write(text, False, "dev", True), text


def test_data_query_still_requires_explicit_deliverable():
    text = "计算这个月的收益率并输出到 /tmp/report.csv"
    assert is_data_query(text)
    assert needs_write(text, False, "dev", True)


def test_reference_path_named_analyze_does_not_disable_writes():
    text = (
        "TTS模型训练与评测：D:\\work\\git\\demo\n"
        "测试实现参考：D:\\work\\git\\demo\\test\\analyze\n"
        "请你分析为什么训练失败，判断 v4、v5、v3 哪个是冠军。\n"
        "把HTML页面保存到：D:\\work\\git\\html\\tts"
    )
    assert not read_only_requested(text)
    assert needs_write(text, False, "dev", True)


def test_reference_path_named_review_does_not_disable_writes():
    text = "参考 D:\\work\\review\\notes.md 修复登录 bug"
    assert not read_only_requested(text)
    assert needs_write(text, False, "dev", True)


def test_reference_repo_read_only_does_not_block_scoped_write_task():
    text = (
        "开发豪源官网：\n"
        "- 产品仓库（只读参考）：D:\\Env\\git-299\\hao-yuan；禁止写入、提交、切换分支或启停其中服务。\n"
        "- 唯一根目录：D:\\Env\\test\\haoyuan-test\\{年-月-日}\\site\\{时间戳}\\\n"
        "- 权限沙盒：仅允许写入唯一项目根目录；产品仓库只读。\n"
        "- 前端目录 web，Vue3，无后端，纯静态；自测并部署后告知访问链接。"
    )
    assert not read_only_requested(text)
    assert needs_write(text, False, "dev", True)


def test_whole_task_read_only_wording_still_holds():
    text = "只做分析，不要修改代码，把评估报告导出到 D:\\work\\git\\html\\tts\\report.html"
    assert read_only_requested(text)


def test_explicit_output_overrides_read_only_wording():
    text = "只做分析，不要修改代码，把评估报告导出到 D:\\work\\git\\html\\tts\\report.html"
    assert read_only_requested(text)
    assert needs_write(text, False, "dev", True)


def test_read_only_request_without_output_path_skips_writes():
    text = "只分析 git/demo/test/analyze 目录下的代码，review 一下模块划分"
    assert read_only_requested(text)
    assert not needs_write(text, False, "dev", True)


def test_general_agent_keeps_chat_tools_in_lite_mode():
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tools = _Tools(_GeneralAgent.tools)
    names = runtime._tools_for(_GeneralAgent(), "general", True, True, "你好")
    for name in ("system_info", "calculator", "now", "echo", "web_fetch"):
        assert name in names, name


def test_general_agent_has_web_fetch_without_workspace():
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tools = _Tools(_GeneralAgent.tools)
    names = runtime._tools_for(_GeneralAgent(), "general", True, False, "现在股价多少")
    assert "web_fetch" in names


def test_html_document_with_video_mentions_routes_to_coding():
    text = (
        "帮我书写一个个人副业创业成功的小说，一个HTML页面书写一季的内容。"
        "第一季要录制10个推广视频发布到哔哩哔哩，输出到 D:\\work\\git\\test\\haoyuan-xiaoshuo"
    )
    assert detect_kind(text) == "dev"


def test_plan_request_routes_to_plan():
    assert detect_kind("写一份商业计划书") == "plan"


def test_debug_request_routes_to_coding():
    assert detect_kind("修复视频剪辑脚本的 bug") == "dev"


def test_casual_prompt_skips_workspace_memory(tmp_path):
    (tmp_path / "AGENTS.md").write_text("WORKSPACE MEMORY", encoding="utf-8")
    session = {
        "workspace": str(tmp_path),
        "plan": json.dumps({"title": "Plan", "steps": [{"s": "pending", "t": "do work"}]}),
    }
    runtime = AgentRuntime.__new__(AgentRuntime)
    prompt = runtime._system_prompt(
        session,
        _DummyAgent(),
        "general",
        "mock",
        "mock-deterministic",
        "dev",
        True,
        False,
        [],
        "",
        "",
        True,
    )
    assert "Conversation mode" in prompt
    assert "WORKSPACE MEMORY" not in prompt
    assert "Current plan" not in prompt



def test_optimization_edits_are_writes_but_howto_questions_are_readonly():
    for text in (
        "还是改为在当前窗口打开，用户体验不好，有优化方法吗，请优化",
        "把豪源文档菜单改为当前窗口打开并优化首屏加载",
        "改回当前窗口打开",
        "菜单栏加入豪源文档",
    ):
        assert not is_information_request(text), text
        assert needs_write(text, False, "dev", True), text
    for text in (
        "有优化方法吗",
        "这个页面怎么优化",
        "如何优化页面加载速度？",
        "帮我看看有没有优化方法",
    ):
        assert is_information_request(text), text
        assert not needs_write(text, False, "dev", True), text


def test_inspection_questions_are_read_only():
    for text in (
        "当前服务器有什么站点",
        "服务器现在什么情况",
        "看一下服务器状态",
        "帮我看看 nginx 配置",
        "检查一下磁盘占用",
        "分析一下为什么训练失败",
        "介绍一下这个仓库的架构",
        "跑一下测试看看结果",
        "看看日志有没有报错",
        "不要修改代码，我只是问一下",
        "不要修改，只分析服务器情况",
    ):
        assert is_information_request(text), text
        assert not needs_write(text, False, "dev", True), text


def test_explicit_change_wins_over_inspection():
    for text in (
        "修复服务器上的 nginx 配置",
        "在服务器上创建一个页面",
        "分析这个项目并写一份报告",
        "查看并修复登录 bug",
        "看看代码然后改一下",
        "把日志清理一下",
    ):
        assert not is_information_request(text), text
        assert needs_write(text, False, "dev", True), text


def test_inspection_prompt_forbids_writes():
    runtime = AgentRuntime.__new__(AgentRuntime)
    prompt = runtime._system_prompt(
        {"workspace": "/tmp/repo", "plan": ""},
        _DummyAgent(),
        "dev",
        "mock",
        "mock-deterministic",
        "dev",
        False,
        False,
        [],
        "",
        "",
        False,
        "",
        "",
        False,
        False,
        True,
    )
    assert "Read-only inspection mode" in prompt
    assert "Coding protocol" not in prompt
    assert "never call ask_user" in prompt
