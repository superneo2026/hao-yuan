"""Intent classification, workspace helpers and deliverable target detection.

Pure-ish helpers moved out of ``core.runtime`` so the agent loop stays focused on
orchestration. All public names are re-exported from ``core.runtime`` for
backwards compatibility with existing callers and tests.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from configs.configs import VERIFY_CMD_HINTS
from core import delivery as delivery_mod
from core import outcome as outcome_mod
from harness import sysinfo


TERMINAL_STATUSES = {"done", "error", "cancelled"}

COMPLEX_HINTS = (
    "实现", "开发", "重构", "修复", "调试", "排错", "排查", "部署", "上线", "迁移", "接入", "集成",
    "架构", "设计", "优化", "性能", "安全", "数据库", "接口", "算法", "并发", "缓存", "测试", "方案",
    "计划", "规划", "分析", "调研", "评估", "对比", "整个项目", "全量", "批量", "自动化", "脚本",
    "爬虫", "定时", "视频", "音频", "渲染", "剪辑", "字幕", "导出", "水印", "合成", "构建", "网页",
    "站点", "文档站", "可视化", "架构图", "大屏", "落地页", "设计系统", "响应式",
)
SIMPLE_HINTS = (
    "你好", "谢谢", "在吗", "是什么", "什么是", "什么意思", "解释一下", "介绍一下", "总结一下",
    "翻译", "区别", "为什么", "怎么写", "怎么用", "报错什么意思", "格式化", "改写",
)
DEBUG_HINTS = (
    "修复", "修一下", "修好", "缺陷", "报错", "失败", "调试", "排查", "定位问题", "跑不过",
    "测试不过", "failing", "fix", "bug", "debug", "error", "regression",
)
TERMINAL_HINTS = ("命令", "终端", "环境", "安装", "部署", "启动服务", "docker", "install", "deploy", "setup", "shell")
REPORT_HINTS = ("报告", "分析", "总结", "方案", "计划书", "调研", "report", "analysis")
WEB_ARTIFACT_INTENT = (
    "html", "htm", "css", "javascript", "typescript", "vue", "react", "svelte",
    "网页", "页面", "网站", "站点", "前端", "代码", "程序",
)
CODE_WORK_INTENT = (
    "修复", "修一下", "修好", "调试", "排查", "定位问题", "跑不过", "测试不过", "报错",
    "bug", "debug", "regression", "failing",
)
_PLAN_INTENT_RE = re.compile(r"(写|生成|做|出|制定|策划|规划).{0,10}(方案|计划书|计划|报告)|商业计划|调研报告|可行性分析|方案计划书")
_PATH_RE = re.compile(
    r"[\w./\\-]+\.(py|js|ts|tsx|vue|java|go|rs|c|cpp|h|hpp|json|ya?ml|toml|md|sql|sh|bat|ps1|css|html)\b",
    re.I,
)
# Research/evaluation deliverables need the full toolset even when the router
# considers them "normal": subagents, reference diffing, baseline evidence and
# high reasoning are part of the task, not optional polish. Lite mode used to
# swallow exactly those capabilities.
_RESEARCH_HINTS = re.compile(
    r"预训练|训练计划|训练方案|技术方案|方案计划|实施方案|解决方案|可行性|调研|评估|对比|复盘|审计|评审|报告|"
    r"benchmark|feasibility|survey|research|postmortem|audit",
    re.I,
)
_CODE_RE = re.compile(r"(^|\n)\s*(def |class |function |import |from |const |let |var |public |private |func |package |interface |async )")
_NEGATION_RE = re.compile(r"(?:不要|无需|不用|不必|禁止|别)[^。；;！!\n]{0,24}")
_SMALLTALK_RE = re.compile(
    r"^("
    r"(?:你|您)+好|哈喽|哈啰|嗨|(?:hi|hello|hey)(?:\s+there)?|howdy|在吗|在不在|在么|"
    r"早上好|中午好|下午好|晚上好|早安|晚安|good\s+(?:morning|afternoon|evening|night)|"
    r"最近(?:怎么样|好吗|如何|咋样|忙吗|在干嘛)|这几天(?:怎么样|好吗|如何)|今天(?:怎么样|好吗|如何)|还好吗|在干嘛|忙吗|"
    r"how\s+are\s+you(?:\s+doing)?|how's\s+it\s+going|nice\s+to\s+meet\s+you|"
    r"谢谢(?:你|您)?|感谢(?:你|您)?|多谢|辛苦了|thanks|thank you|thx|3q|再见|拜拜|bye|goodbye|"
    r"你是谁|你是哪位|你叫什么(?:名字)?|你的名字(?:是)?(?:什么|啥)?|你是什么|你能做什么|你会做什么|"
    r"你能干什么|你会干什么|你会啥|你的能力(?:是什么|如何|怎么样)?|介绍一下你自己|自我介绍|介绍下你自己|"
    r"嗯|哦|噢|好的|好|行|ok|okay|收到|明白|了解|哈哈|嘿嘿|嘻嘻"
    r")[呀啊哦吧啦呢嘛哈哟了吗呗喔的~～!！。，,.?？…\s]*$",
    re.I,
)
_QA_START_RE = re.compile(r"^(?:请问|可以|能不能|能否|可不可以|是否|如何|怎么|怎样|为什么|为啥|什么|哪些|哪个|多少|多久|会不会|有没有|要不要|该不该|是不是|how|what|why|which|who|when|where|can|could|is|are|do|does|should|would)", re.I)
_REQUEST_MARK_RE = re.compile(r"(?:帮我|帮忙|请你|麻烦你|给我|替我|代为|执行一下|开始做|直接做|help\s+(?:me|us))", re.I)
# Data / finance / quantitative questions look like short "general questions" but
# are real work: they need live data (web_fetch / run_shell) and arithmetic, not
# a chat reply. Treat them as tasks so intent routing cannot switch the tools off.
_DATA_QUERY_RE = re.compile(
    r"计算|算一下|算算|测算|估算|统计|回测|"
    r"盈利|亏损|盈亏|收益|利润|回报|赚了|亏了|涨了|跌了|"
    r"股价|行情|报价|市值|汇率|利率|收益率|估值|市盈率|净值|"
    r"买入|卖出|持仓|仓位|投资|定投|复利|年化|"
    r"交易日|交易情况|成交|开盘价|收盘价|走势|涨跌|涨停|跌停|"
    r"股票|基金|债券|期货|港股|美股|比特币|加密货币|币价|"
    r"数据集|百分比|占比|平均值|中位数|增长率|同比|环比|"
    r"\b(?:stock|share\s+price|cagr|revenue|profit|loss|drawdown|backtest|portfolio|"
    r"calculate|compute|statistics|percentage|benchmark)\b",
    re.I,
)

CHAT_ACTION_HINTS = (
    "帮我", "帮忙", "请你", "麻烦你", "给我", "替我", "代为",
    "执行", "运行", "启动", "停止", "重启", "关闭", "安装", "部署", "构建", "编译",
    "测试", "修复", "修改", "改成", "改一下", "改下", "调整", "替换", "换成", "重构", "实现", "开发",
    "创建", "新建", "编写", "写入", "写个", "写一个", "写一下", "添加", "增加", "加上", "补上", "删除",
    "移除", "删掉", "去掉", "重命名", "移动", "复制", "处理", "弄", "搞", "做个", "做一个", "做一下",
    "查看", "看看", "看一下", "读取", "打开", "列出", "搜索", "查找", "查一下", "检查", "定位", "分析",
    "审查", "评审", "优化", "调试", "排查", "提交", "回滚", "合并", "拉取", "推送", "生成", "设计",
    "规划", "继续", "接着", "下一步", "往下", "开始",
    "change", "adjust", "replace", "tweak", "improve",
    "write", "create", "add", "implement", "fix", "debug", "refactor", "update", "modify", "delete",
    "remove", "rename", "move", "copy", "run", "execute", "build", "compile", "test", "install",
    "deploy", "start", "stop", "restart", "open", "read", "list", "search", "find", "show", "check",
    "analyze", "review", "optimize", "generate", "design", "plan", "commit", "push", "pull", "merge",
    "continue", "proceed",
)
CHAT_CONTEXT_HINTS = (
    "项目", "仓库", "代码", "文件", "目录", "工作区",
    "日志", "分支", "配置", "函数", "模块", "页面", "前端", "后端", "脚本", "命令",
    "project", "repo", "code", "file", "directory", "workspace",
    "branch", "config", "function", "module", "page",
    "frontend", "backend", "script", "command", "error", "bug",
)

READONLY_TOOLS = (
    "read_file", "read_range", "search_symbol", "glob", "grep", "list_dir", "project_scan",
    "baseline_audit", "doc_consistency", "web_screenshot", "describe_image",
    "reference_digest", "reference_compare", "web_audit", "web_fetch",
)
# Tools whose only argument of interest is a file path; loop detection counts
# these per path instead of per exact argument (shifting start/end by a few lines
# used to produce a fresh fingerprint on every call and evade the guard).
_PATH_READ_TOOLS = frozenset({"read_file", "read_range", "reference_digest", "reference_compare", "list_dir"})
# Read-only tools plus shell commands are safe to de-duplicate: re-running the exact
# same command with the same args yields nothing new (observed: the model re-running
# one `python -c` budget calculation 20+ times).
_DUPLICATE_TOOLS = frozenset(READONLY_TOOLS) | {"run_shell"}
# File mutations that can be applied in parallel when they target different
# paths. Shell/delete/move stay sequential because their side effects are not
# path-scoped in a way the runtime can reason about cheaply.
_PARALLEL_WRITE_TOOLS = frozenset({"write_file", "edit_file", "multi_edit", "apply_patch"})
# Local, read-only tools that can start as soon as the provider finishes their
# arguments, while the rest of the model response is still streaming. Network
# and user-blocking tools are deliberately excluded.
_EARLY_TOOLS = frozenset(
    {
        "read_file",
        "read_range",
        "list_dir",
        "grep",
        "glob",
        "search_symbol",
        "project_scan",
        "reference_digest",
        "reference_compare",
        "web_audit",
        "doc_consistency",
        "baseline_audit",
    }
)

# Shell commands that materialise workspace files. A task can be completed entirely
# through the shell (heredoc, redirect, python -c, tee ...), so these writes must be
# tracked exactly like write_file/edit_file. Otherwise the write/verify gates keep
# nudging the model to "actually modify the workspace" after it already finished,
# which costs extra steps and tokens without improving the outcome.
_SHELL_WRITE_RE = re.compile(
    r"(?:^|[;&|]\s*)>{1,2}(?!&|\s*/dev/null)\s*\S|"
    r"\btee\b|\bcp\b|\bmv\b|\btouch\b|\bmkdir\b|\bsed\s+-i\b|\bdd\b|"
    r"\bopen\([^)]*['\"][wax]+|\bwrite_text\(|\bwrite_bytes\(|"
    r"\bto_csv\(|\bto_json\(|\bto_parquet\(|\bjson\.dump\(|\byaml\.dump\(|\bsavefig\(|"
    r"\bnp\.save|\bpd\.to_|\bshutil\.copy|\bshutil\.move",
    re.I,
)
# Interpreted languages: running the script the agent just wrote counts as a real
# verification step, even when no test/lint/build command is involved.
_SCRIPT_RUN_RE = re.compile(
    r"\b(?:python3?|pytest|node|deno|bun|ruby|perl|php|bash|sh|go\s+run|cargo\s+run|"
    r"java|dotnet\s+run|Rscript)\b",
    re.I,
)
_WEB_TOOL_RE = re.compile(
    r"\.(?:html?|css|scss|sass|less|vue|svelte|jsx|tsx)\b|"
    r"\b(?:html|css|web|frontend|front-end|website|landing|page|responsive|react|vue|svelte)\b|"
    r"网页|页面|站点|网站|前端|响应式|落地页|设计系统|大屏|参考页|参考文件",
    re.I,
)


def shell_wrote_files(command: str) -> bool:
    return bool(command and _SHELL_WRITE_RE.search(command))


def looks_like_verification(command: str) -> bool:
    lowered = (command or "").lower()
    if any(hint in lowered for hint in VERIFY_CMD_HINTS):
        return True
    return bool(_SCRIPT_RUN_RE.search(command or ""))


def shell_progress(command: str, output: str) -> bool:
    """A successful build/install/verification command is real progress.

    ``run_shell`` reports a non-zero exit inside the output text (``[exit N]``)
    and still returns ``ok=True``, so the exit code is checked on the text here.
    """
    text = str(output or "")
    if "[exit 0]" not in text:
        return False
    return bool(
        looks_like_verification(command)
        or outcome_mod.is_build_command(command)
        or outcome_mod.is_install_command(command)
    )


def wants_web_tools(text: str) -> bool:
    return bool(_WEB_TOOL_RE.search(text or ""))


_DOC_TEXT_RE = re.compile(r"简历|resume|\bcv\b|求职|报告|提案|文档|自荐|cover\s+letter|portfolio", re.I)
_DEBUG_TEXT_RE = re.compile(r"修复|调试|报错|失败|排查|\bbug\b|\berror\b|pytest|测试不过|regression|failing", re.I)


_DOC_TARGET_EXTS = (".html", ".htm", ".md")

# Research requests ("调研/研究/综述/...") without an explicit artifact or depth
# marker are answered cheaply in chat; they must not trigger write/code loops.
_RESEARCH_REQUEST_RE = re.compile(
    r"调研|研究|综述|梳理|盘点|行业分析|技术选型|现状分析|趋势分析|对比分析|比较分析|"
    r"\b(?:survey|research|investigate|landscape|state\s+of)\b",
    re.I,
)
_RESEARCH_DEPTH_RE = re.compile(
    r"深度|深入|系统性|系统调研|系统研究|全面调研|全面研究|全面分析|详尽|详细调研|详细研究|"
    r"多维度|综合性|综合调研|综合研究|白皮书|研报|调研报告|研究报告|可行性研究|"
    r"\b(?:in[-\s]?depth|comprehensive|deep\s+(?:research|dive|survey))\b",
    re.I,
)
_RESEARCH_ARTIFACT_RE = re.compile(
    r"(?:写|编写|撰写|生成|输出|保存|导出|做成|制作|交付|设计|搭建|开发).{0,16}"
    r"(?:报告|文档|方案|页面|网页|站点|网站|html|htm|markdown|pdf|文件|表格|幻灯片|ppt|白皮书|"
    r"report|document|page|site|website)"
    r"|(?:报告|文档|方案|页面|网页|html|markdown|文件|report|document|page).{0,10}"
    r"(?:保存|输出|写到|写入|放到|存到|导出|生成|交付|save|write|output|export)",
    re.I,
)
_RESEARCH_WORKSPACE_REF_RE = re.compile(
    r"这个仓库|该仓库|本仓库|这个项目|该项目|本项目|当前项目|仓库|项目代码|源码|代码库|工作区|"
    r"这个文件|当前目录|本地目录|本地文件|\.py\b|\.js\b|\.vue\b|\.ts\b|\.go\b|\.rs\b",
    re.I,
)
# "实现AI团队技术/实现方法" inside a research topic is a noun phrase, not an
# imperative to modify code. Strip it before checking change verbs.
_RESEARCH_IMPLEMENT_TOPIC_RE = re.compile(
    r"实现[^，。；;！!？?\n]{0,16}?(?:技术|方法|方案|原理|路径|方式|机制|手段|思路)",
    re.I,
)


def is_research_request(text: str) -> bool:
    value = (text or "").strip()
    if not value or not _RESEARCH_REQUEST_RE.search(value):
        return False
    return not _RESEARCH_WORKSPACE_REF_RE.search(value)


def research_depth(text: str) -> str:
    value = (text or "").strip()
    if not is_research_request(value):
        return ""
    return "deep" if _RESEARCH_DEPTH_RE.search(value) else "brief"


def is_research_brief(text: str) -> bool:
    value = text or ""
    if research_depth(value) != "brief":
        return False
    if _RESEARCH_ARTIFACT_RE.search(value):
        return False
    return not extract_output_targets(value, "")

_WEB_LANDING_HINTS = (
    "官网", "主站", "官方", "品牌", "landing", "official", "marketing", "落地页", "网站",
    "站点", "论坛", "社区", "博客", "forum", "community", "blog",
)


def _looks_like_web_landing(text: str) -> bool:
    lowered = (text or "").lower()
    return any(hint in lowered for hint in _WEB_LANDING_HINTS)


def wants_document_workflow(text: str, write_required: bool, kind: str, output_targets: list[str]) -> bool:
    """True for plan/report/page deliverables, false for code changes.

    Such tasks need the document workflow and the research protocol, not the
    coding protocol; the request is about producing a document, not changing
    repository code.
    """
    if not write_required or kind == "general" or is_casual_chat(text or ""):
        return False
    if kind == "plan":
        return True
    if any(hint in (text or "") for hint in CODE_WORK_INTENT) or _CODE_RE.search(text or ""):
        return False
    if _APP_BUILD_RE.search(text or ""):
        return False
    if _EXISTING_CODE_EDIT_RE.search(text or "") and not _DOC_WORDING_RE.search(text or ""):
        return False
    research = bool(_RESEARCH_HINTS.search(text or "")) or wants_web_tools(text or "")
    for target in output_targets:
        lowered = target.lower()
        if lowered.endswith(_DOC_TARGET_EXTS):
            return True
        # A bare directory is a document target only for plan/report/page work;
        # "write the script into D:\proj\scripts" must stay a coding task.
        if os.path.isdir(target) and research:
            return True
    return research and wants_web_tools(text or "")


def curate_skills(skills: list, text: str) -> list:
    """Keep one coherent playbook family instead of stacking conflicting ones.

    A realtime cockpit prompt matched web-realtime-app + web-app-vue +
    web-delivery; the generic landing-page rules then fought the cockpit
    blueprint and the 8k budget truncated all three. Specific blueprints win.
    """
    names = [getattr(skill, "name", "") for skill in skills]
    kit_family = {"web-delivery-kit", "fullstack-community-kit", "realtime-voice-kit"}
    web_family = {"web-app-vue", "web-delivery", "web-realtime-app", "web-product-ui"} | kit_family
    if "web-realtime-app" in names:
        keep = {"web-realtime-app", "realtime-voice-kit"}
        kept = [skill for skill in skills if getattr(skill, "name", "") in keep]
        return kept or [skill for skill in skills if getattr(skill, "name", "") == "web-realtime-app"]
    if "web-product-ui" in names:
        keep = {"web-product-ui", "web-app-vue"} | kit_family
        kept = [skill for skill in skills if getattr(skill, "name", "") in keep]
        return kept or skills
    if any(name in web_family for name in names):
        # Drop generic release/python auxiliary playbooks for web delivery tasks;
        # keep kit playbooks so the model knows the production templates/tests.
        kept = [skill for skill in skills if getattr(skill, "name", "") in web_family]
        return kept or skills
    return skills


def relevant_skills(skills: list, text: str) -> list:
    """Drop domain skills that BM25 pulled in on incidental keyword overlap.

    web/document/debug playbooks are large; shipping them into every prompt for a
    plain repo or math task bloats each request and distracts the model.
    """
    web = wants_web_tools(text)
    doc = bool(_DOC_TEXT_RE.search(text or ""))
    debug = bool(_DEBUG_TEXT_RE.search(text or ""))
    kept = []
    for skill in skills:
        name = getattr(skill, "name", "")
        if name == "web-delivery" and not web:
            continue
        if name == "document-delivery" and not doc:
            continue
        if name == "debug-loop" and not debug:
            continue
        kept.append(skill)
    return kept


def estimate_complexity(text: str, plan_active: bool = False) -> str:
    text = (text or "").strip()
    if not text:
        return "normal"
    score = 0
    if len(text) > 280:
        score += 2
    elif len(text) > 80:
        score += 1
    if "```" in text or _CODE_RE.search(text):
        score += 2
    if _PATH_RE.search(text):
        score += 1
    hits = sum(1 for hint in COMPLEX_HINTS if hint in text)
    if hits:
        score += 2 + min(hits - 1, 2)
    if any(hint in text.lower() for hint in ("refactor", "implement", "debug", "deploy", "optimize", "migrate", "architecture")):
        score += 2
    if len(text) < 60 and any(hint in text for hint in SIMPLE_HINTS):
        score -= 1
    if plan_active:
        score += 3
    if score >= 3:
        return "complex"
    if score <= 0:
        return "simple"
    return "normal"


def detect_task_type(text: str) -> str:
    lowered = (text or "").lower()
    if any(hint in lowered for hint in DEBUG_HINTS):
        return "debug"
    if any(hint in lowered for hint in TERMINAL_HINTS):
        return "terminal"
    if any(hint in lowered for hint in REPORT_HINTS) and not _PATH_RE.search(text or ""):
        return "report"
    return "dev"


def detect_kind(text: str) -> str:
    lowered = (text or "").lower()
    # Explicit code/web artifacts must win over incidental keyword matches: a
    # task that only mentions a video while publishing, or that references an
    # HTML page, is a coding task. Otherwise it is routed to the read-only
    # plan agent and can never write the requested file.
    if any(hint in lowered for hint in WEB_ARTIFACT_INTENT):
        return "dev"
    if _PLAN_INTENT_RE.search(text or "") and not _PATH_RE.search(text or ""):
        return "plan"
    if any(hint in lowered for hint in CODE_WORK_INTENT):
        return "dev"
    return "dev"


def is_smalltalk(text: str) -> bool:
    value = (text or "").strip()
    if not value or len(value) > 30:
        return False
    if any(hint in value for hint in COMPLEX_HINTS):
        return False
    return bool(_SMALLTALK_RE.match(value))


def is_question(text: str) -> bool:
    value = (text or "").strip()
    if is_smalltalk(value):
        return True
    if _REQUEST_MARK_RE.search(value):
        return False
    return bool(_QA_START_RE.match(value)) and not _PATH_RE.search(value)


def is_data_query(text: str) -> bool:
    """True for finance/data/compute questions that need real tools, not chat."""
    return bool(_DATA_QUERY_RE.search(text or ""))


def is_casual_chat(text: str) -> bool:
    """Detect greetings, social chat and general questions that need no workspace work."""
    value = (text or "").strip()
    if not value:
        return False
    if is_smalltalk(value):
        return True
    if is_data_query(value):
        return False
    # "Is X installed / running on this server?" reads like a short, keyword-poor
    # question, but it needs live host inspection. Never downgrade it to chat.
    if sysinfo.wants_host_probe(value):
        return False
    if _is_non_technical_consultation(value):
        return True
    # A short imperative such as "写一份笔记" is a real task even though it is
    # under the chat length threshold and uses no technical keywords.
    if _MUTATION_INTENT_RE.search(value):
        return False
    if len(value) > 80:
        return False
    if _PATH_RE.search(value) or _CODE_RE.search(value):
        return False
    lowered = value.lower()
    if any(hint in value for hint in CHAT_ACTION_HINTS):
        return False
    if any(hint in value for hint in COMPLEX_HINTS):
        return False
    if any(hint in lowered for hint in DEBUG_HINTS + TERMINAL_HINTS):
        return False
    if any(hint in lowered for hint in CHAT_CONTEXT_HINTS):
        return False
    return not _REQUEST_MARK_RE.search(value)


SPEC_AUDIT_HINTS = (
    "要求", "必须", "不得", "禁止", "保留", "兼容", "边界", "并发", "幂等", "原子",
    "默认", "补齐", "严格", "所有", "每个", "至少", "不能", "不要修改", "无损",
    "不一致", "超时", "重试", "熔断", "校验",
)


HARD_AUDIT_HINTS = (
    "并发", "幂等", "熔断", "重试", "线程", "事务", "回滚", "版本", "严格", "确定性", "竞态", "超时",
)


def needs_spec_audit(text: str, level: str, workspace: bool, kind: str, qa: bool) -> bool:
    if not workspace or qa or kind not in ("dev", "coding") or level != "complex":
        return False
    value = text or ""
    lowered = value.lower()
    if "版本" not in value and "schema" not in lowered and "migration" not in lowered:
        return False
    return sum(1 for hint in SPEC_AUDIT_HINTS if hint in value) >= 2


_READ_ONLY_HINTS_CN = (
    "不要修改", "只读", "仅分析", "只分析", "分析一下", "解释", "审查", "评审", "评估",
)
# English hints must match whole words. Substring matching used to flip a whole
# task to read-only when a reference directory was literally named ``analyze``
# (e.g. ``D:\repo\test\analyze``), silently dropping the requested deliverable.
_READ_ONLY_HINTS_EN = re.compile(
    r"(?<![A-Za-z0-9_])(?:review|explain|analy[sz]e|analysis)(?![A-Za-z0-9_])", re.I
)
# Path/URL-ish tokens are stripped before hint matching so words inside a path
# never count as intent.
_PATH_TOKEN_RE = re.compile(r"[^\s\"'<>|，。；、）】]*[\\/][^\s\"'<>|，。；、）】]*")
# A task may mark a *reference* repo as read-only while explicitly allowing
# writes to its own output directory ("仅允许写入唯一项目根目录"). The scoped
# allow-write clause must win over the reference-only "只读" wording.
_WRITE_SCOPE_RE = re.compile(
    r"(?:仅|只)?允许(?:写入|创建|修改)|(?:可|可以)(?:写入|创建|修改)|"
    r"(?:写入|创建|新建)(?:到|至)?\s*(?:唯一|本项目|项目|独立)?\s*(?:根)?目录",
    re.I,
)
# Full app builds (Vue3/Vite/npm/backend/database) are coding deliverables, not
# document-workflow deliverables even if they mention competitor comparisons.
_APP_BUILD_RE = re.compile(
    r"(?<![A-Za-z0-9_])vue3?(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])vite(?![A-Za-z0-9_])|"
    r"(?<![A-Za-z0-9_])nuxt(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])react(?![A-Za-z0-9_])|"
    r"(?<![A-Za-z0-9_])next\.?js(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])package\.json(?![A-Za-z0-9_])|"
    r"(?<![A-Za-z0-9_])(?:npm|pnpm|yarn)(?![A-Za-z0-9_])|"
    r"前端(?:目录|采用|使用|开发|项目)|后端|数据库|全栈|前后端|fastapi|sqlite|express|flask|django",
    re.I,
)
# Requests to change an existing page/menu/style/link are code edits, not
# document authoring. Report/plan wording stays on the document workflow.
_EXISTING_CODE_EDIT_RE = re.compile(
    r"(?:改为|改回|改成|改到|优化|改进|修复|调整|更新|升级|重构|重写|修正|完善|简化|精简|美化|替换|换成|"
    r"删除|移除|隐藏|关闭|打开).{0,40}(?:页面|首屏|样式|菜单|导航|按钮|链接|窗口|布局|组件|图标|加载|性能|体验|文案|页脚|页头)"
    r"|(?:页面|首屏|样式|菜单|导航|按钮|链接|布局|组件|加载|性能|体验).{0,40}"
    r"(?:改为|改回|改成|改到|优化|改进|修复|调整|更新|升级|重构|重写|修正|完善|简化|精简|美化|替换|换成|删除|移除|隐藏|关闭|打开)"
    r"|(?:这个|该|本|当前|现有)(?:页面|网站|站点|项目|菜单|组件|样式|功能|文件|代码)"
    r"|(?:optimize|optimise|improve|enhance|fix|update|adjust|refactor|rewrite|replace|remove|hide|change)"
    r".{0,40}(?:page|site|website|header|nav|menu|button|link|layout|style|loading|hero|component|footer)",
    re.I,
)
_DOC_WORDING_RE = re.compile(
    r"报告|文档|方案|计划|简历|提案|白皮书|论文|report|document|proposal|plan|resume|résumé|whitepaper",
    re.I,
)

# Personal/career/health/etc. consultations use change verbs such as "实现"
# ("实现财务自由") without being coding work. Only let such verbs imply a
# workspace task when the message also carries real technical context or an
# explicit deliverable path. Otherwise keep the turn in conversation mode so
# the coding agent never starts scanning the workspace or writing files.
_TECH_CONTEXT_RE = re.compile(
    r"项目|仓库|代码|源码|文件|目录|路径|工作区|日志|分支|配置|环境|依赖|函数|方法|模块|组件|接口|"
    r"api|服务端|客户端|前端|后端|页面|网页|网站|站点|数据库|数据表|脚本|命令|终端|部署|上线|测试|"
    r"构建|编译|调试|修复|报错|异常|bug|error|程序|软件|应用|系统|平台|工具|插件|爬虫|抓取|训练|模型|"
    r"算法|数据|json|html|css|sql|python|java|golang|node|vue|react|docker|git|linux|windows|"
    r"实现.{0,8}(?:功能|接口|页面|网页|网站|脚本|工具|系统|模块|服务|程序|应用|插件|方法|函数|组件|流程|"
    r"算法|策略|逻辑|能力|支持)",
    re.I,
)
_LIFE_ADVICE_HINTS = (
    "财务自由", "财富自由", "自由", "人生", "职业", "生涯", "生活", "成长", "自律", "习惯",
    "焦虑", "迷茫", "改变世界", "价值观", "幸福", "健康", "减肥", "健身", "学习计划", "读书",
    "副业", "创业", "赚钱", "收入", "存钱", "理财", "未来", "规划人生", "个人发展", "职业规划", "程序员",
    "第一桶金", "变现", "财富",
)
_ADVICE_QUESTION_RE = re.compile(
    r"你觉得|你认为|是否合理|合理吗|可行吗|值得吗|该不该|要不要|建议|怎么看|看法|怎么办|如何选择|"
    r"能不能实现|能实现吗|现实吗|靠谱吗",
    re.I,
)
# Advisory questions such as "我适合开发什么软件产品" contain change verbs
# (开发/做/学) and generic nouns (软件/产品) but are not instructions to modify
# a workspace. Concrete code/workspace targets ("修复登录 bug", "写个脚本",
# "保存到 D:\x") below still keep them as real tasks.
_ADVICE_INTENT_RE = re.compile(
    r"适合(?:我|自己)?(?:做|学|选|从事|进入|打造|创建|开发|写|搞|干)|"
    r"(?:该|应该|值得|要不要|该不该|建议|推荐).{0,10}(?:开发|做|学|选|从事|打造|创建|写|搞|干)|"
    r"(?:开发|做|学|选|从事|打造|创建|写|搞|干)什么.{0,10}(?:软件|产品|项目|方向|领域|工具|应用|东西)|"
    r"(?:什么|哪个).{0,6}(?:方向|领域|产品|软件|项目).{0,6}(?:适合|好|赚钱|有前景)|"
    r"如何选择|怎么选|选哪个方向|有什么方向",
    re.I,
)
_CONCRETE_TECH_TARGET_RE = re.compile(
    r"文件|目录|路径|代码|源码|仓库|项目代码|接口|模块|组件|服务|进程|端口|配置|日志|分支|"
    r"数据库|数据表|脚本|测试|部署|上线|报错|异常|修复|安装|运行|启动|停止|构建|编译|调试|"
    r"\b(?:bug|error|api|sql|json|html|css|js|py|file|path|repo|code|script|deploy|test)\b|"
    r"\.[a-z0-9]{1,6}\b",
    re.I,
)


def _is_advice_consultation(value: str) -> bool:
    if not _ADVICE_INTENT_RE.search(value):
        return False
    return not _CONCRETE_TECH_TARGET_RE.search(value)


# Conservative permission evidence: a write task must point at something real
# (a path/output target, a workspace/code reference, an explicit imperative, or a
# concrete deliverable). Bare topic words such as "开发/软件" must never grant
# write/shell/workspace-scan permissions on their own.
_WORKSPACE_EVIDENCE_RE = re.compile(
    r"这个仓库|该仓库|本仓库|这个项目|该项目|本项目|当前项目|仓库|项目代码|源码|代码库|工作区|"
    r"这个文件|当前目录|本地目录|本地文件|整个项目|"
    r"\b(?:repo|repository|workspace|codebase|project)\b",
    re.I,
)
_CONCRETE_DELIVERABLE_RE = re.compile(
    r"文件|目录|路径|代码|源码|仓库|功能|接口|模块|组件|页面|网页|网站|站点|小程序|脚本|"
    r"菜单|导航|菜单栏|侧边栏|侧栏|按钮|页脚|页头|标题|样式|布局|主题|图标|弹窗|对话框|"
    r"表单|卡片|列表|入口|链接|首页|首屏|加载|"
    r"报告|文档|方案|计划|表格|数据库|数据表|测试|配置|日志|报错|异常|bug|error|"
    r"\b(?:page|pages|website|site|header|navbar|nav|menu|button|footer|style|stylesheet|layout|"
    r"theme|icon|modal|component|link|landing|loading|hero)\b|"
    r"\.(?:py|js|ts|tsx|jsx|vue|html?|css|scss|json|ya?ml|md|sql|sh|bat|ps1|go|rs|java|cpp?|h)\b",
    re.I,
)
_REQUEST_PREFIX_RE = re.compile(
    r"^(?:请|帮我|帮忙|麻烦你?|给我|替我|代为|直接|先|然后|再|请你|麻烦|please|just)\s*",
    re.I,
)
_IMPERATIVE_WORK_START_RE = re.compile(
    r"^(?:修复|修好|修一下|调试|实现|开发|重构|编写|写|创建|新建|制作|做|生成|设计|优化|"
    r"修改|改|改为|改回|调整|替换|换成|换为|更新|升级|降级|增强|美化|简化|精简|修正|完善|补齐|补全|改进|提升|适配|"
    r"删除|删掉|移除|去掉|清理|整理|重命名|移动|复制|安装|部署|接入|引入|加入|拆分|封装|抽离|发布|"
    r"配置|设置|启动|停止|重启|关闭|开启|启用|禁用|隐藏|迁移|回滚|提交|推送|合并|拉取|补齐|补充|加上|添加|增加|测试|排查|"
    r"\b(?:fix|create|write|add|implement|refactor|update|modify|delete|remove|build|generate|"
    r"design|optimize|optimise|improve|enhance|polish|simplify|rewrite|tune|enable|disable|hide|"
    r"show|expose|integrate|clean|publish|deploy|install|test|change|adjust|replace|edit|patch)\b)",
    re.I,
)
_CHANGE_CONSTRUCTION_RE = re.compile(
    r"(?:把|将)[^。；;！!\n]{1,80}?(?:改为|改回|改成|改到|换为|换成|替换为|替换成|"
    r"优化|改进|提升|修复|调整|更新|升级|删除|删掉|移除|去掉|重写|改写|简化|精简|美化|增强|适配|发布|"
    r"补齐|补全|补上|加入|添加|新增|接入|引入|隐藏|关闭|打开|启用|开启|加速|提速|拆分|封装|抽离)",
    re.I,
)
_CHANGE_REQUEST_RE = re.compile(
    r"(?:请(?:你|您)?|帮我|帮忙|麻烦你?|给我|替我|直接)\s*(?:把|将)?[^，,。；;！!\n]{0,4}?"
    r"(?:修复|修改|改|优化|改进|提升|调整|更新|升级|新增|添加|加入|删除|替换|重写|实现|开发|创建|生成|部署|发布了?|提交|推送|"
    r"fix|change|update|optimize|optimise|improve|add|edit|patch|write|create|deploy)",
    re.I,
)
_METHOD_QUESTION_RE = re.compile(
    r"(?:有没有|有|有什么|有哪些|能否|能不能).{0,12}(?:方法|办法|方式|建议|方案|技巧|思路|优化点|改进点)",
    re.I,
)
_HOW_CHANGE_QUESTION_RE = re.compile(
    r"(?:怎么|如何|怎样|怎么才能|该如何|用什么办法|用什么方法)\s*.{0,20}?"
    r"(?:修复|修改|改|优化|改进|提升|调整|更新|升级|删除|替换|重写|实现|处理|解决|"
    r"fix|change|update|optimize|optimise|improve|refactor|rewrite)",
    re.I,
)


def has_explicit_work_evidence(text: str, targets: list[str] | None = None) -> bool:
    """True when the request explicitly points at workspace/artifact work."""
    if targets:
        return True
    value = (text or "").strip()
    if not value:
        return False
    if _PLAN_INTENT_RE.search(value) or _RESEARCH_ARTIFACT_RE.search(value):
        return True
    if _PATH_RE.search(value) or _PATH_TOKEN_RE.search(value) or _CODE_RE.search(value):
        return True
    if _WORKSPACE_EVIDENCE_RE.search(value):
        return True
    if _REQUEST_MARK_RE.search(value) and (
        _MUTATION_INTENT_RE.search(value) or _CONCRETE_DELIVERABLE_RE.search(value)
    ):
        return True
    unnegated = _NEGATION_RE.sub("", value)
    if _CHANGE_CONSTRUCTION_RE.search(unnegated) or _CHANGE_REQUEST_RE.search(unnegated):
        return True
    stripped = _REQUEST_PREFIX_RE.sub("", value)
    if _IMPERATIVE_WORK_START_RE.match(stripped):
        return True
    if (
        _MUTATION_INTENT_RE.search(value)
        and _CONCRETE_DELIVERABLE_RE.search(value)
        and not _ADVICE_INTENT_RE.search(value)
    ):
        return True
    return False


def _is_non_technical_consultation(text: str) -> bool:
    value = (text or "").strip()
    if not value or len(value) > 400:
        return False
    if is_data_query(value):
        return False
    if _PATH_RE.search(value) or _PATH_TOKEN_RE.search(value) or _CODE_RE.search(value):
        return False
    if _is_advice_consultation(value):
        return True
    tech_value = re.sub(r"程序员|程序媛|开发者|工程师|码农", " ", value)
    if _TECH_CONTEXT_RE.search(tech_value):
        return False
    if any(hint in value for hint in _LIFE_ADVICE_HINTS):
        return True
    return bool(_ADVICE_QUESTION_RE.search(value))

# Strong, explicit change intent. If any of these appear, the user is asking for
# a modification even when the sentence also mentions "看看/分析/服务器".
_MUTATION_INTENT_RE = re.compile(
    r"修复|修好|修一下|修正|调试|定位问题|解决|优化|改进|提升|完善|补齐|补全|适配|"
    r"创建|新建|新增|添加|增加|加上|补上|加入|接入|引入|写入|写个|写一个|写一下|写一份|写一篇|写进|写成|编写|" 
    r"修改|改成|改为|改回|改到|改一下|改下|改动|调整|替换|换成|换为|更新|升级|降级|重构|重写|改写|"
    r"实现|开发|制作|做个|做一个|生成|设计|美化|简化|精简|增强|加速|提速|"
    r"删除|删掉|移除|去掉|清理|清除|整理|归纳|重命名|移动|复制|隐藏|关闭|开启|启用|禁用|迁移|"
    r"拆分|封装|抽离|发布|"
    r"安装|部署|配置一下|设置一下|启动|停止|重启|回滚|提交|推送|合并|拉取|"
    r"\b(?:fix|create|write|add|implement|refactor|update|modify|delete|remove|rename|move|copy|"
    r"generate|build|deploy|install|configure|migrate|upgrade|downgrade|change|adjust|replace|edit|patch|"
    r"save|export|optimize|optimise|improve|enhance|polish|simplify|rewrite|tune|enable|disable|hide|"
    r"show|expose|integrate|clean|publish|speed\s*up)\b",
    re.I,
)
# "Is it installed/running?" question forms. The verb 安装/运行/启动 is a change
# verb in an imperative ("帮我安装 X") but a plain inspection predicate here
# ("有没有安装 X", "在运行吗"), so it must not flip the request to a write task.
_INSTALL_PROBE_RE = re.compile(
    r"(?:是否|有没有|有无|是不是)\s*(?:已经|已|有)?\s*(?:安装|装|部署|运行|启动|在跑|监听|开启)|"
    r"装没装|装没装好|安装了?(?:吗|么|没有|没)|"
    r"在(?:运行|跑|监听)(?:吗|么)|运行着(?:吗|么)|"
    r"启动了?(?:吗|么|没有|没)|"
    r"\b(?:is|are|does|do)\b[^\n]{0,40}\b(?:installed|running|enabled|listening|present)\b|"
    r"\binstalled\b",
    re.I,
)
# Read/understand/observe verbs and question shapes. These dominate a noun such
# as "配置" (which can be an object being inspected, not an action).
_READ_INTENT_RE = re.compile(
    r"了解|知道|告诉我|介绍|说明|解释|讲一下|讲讲|说说|"
    r"什么|哪些|哪个|哪里|多少|是否|有没有|怎么样|如何|为什么|为啥|"
    r"情况|状态|清单|列表|详情|概况|结构|架构|原理|用法|区别|"
    r"看看|看一下|看一看|查看|查询|检查|排查|确认|分析|审查|评审|评估|诊断|"
    r"列出|列举|搜索|查找|读取|打开|跑一下|运行一下|执行一下|"
    r"跑.{0,4}测试|运行.{0,4}测试|执行.{0,4}测试|测试.{0,2}一下|"
    r"\b(?:status|list|show|check|inspect|explain|describe|overview|what|which|how|why|any|review|analy[sz]e)\b",
    re.I,
)
# Subject nouns that make an otherwise short sentence an information request.
_INFO_SUBJECT_RE = re.compile(
    r"服务器|主机|系统|站点|网站|服务|进程|端口|磁盘|内存|cpu|负载|日志|配置|环境|证书|域名|"
    r"项目|仓库|代码|文件|目录|模块|依赖|版本|"
    r"\b(?:server|host|system|site|service|process|port|disk|memory|cpu|load|log|config|"
    r"environment|certificate|domain|project|repo|code|file|directory|module|dependency|version)\b",
    re.I,
)


def is_information_request(text: str) -> bool:
    """True when the user wants to learn/inspect something, not change it.

    This is the human-intent distinction the agent kept missing: "服务器有什么
    站点", "看看日志", "分析一下为什么失败" are read-only questions, while
    "修复服务器配置", "生成报告", "看看并修掉这个 bug" are change requests.
    Explicit change verbs win, unless the sentence only contains a read verb and
    a noun that happens to double as an action ("查看服务器配置").
    """
    value = _PATH_TOKEN_RE.sub(" ", text or "").strip()
    if not value or is_data_query(value):
        return False
    if is_research_brief(text or ""):
        return True
    if _is_non_technical_consultation(text or ""):
        return False
    if is_smalltalk(value) or is_question(value):
        return True
    read = bool(_READ_INTENT_RE.search(value)) or bool(_RESEARCH_REQUEST_RE.search(value))
    install_probe = bool(_INSTALL_PROBE_RE.search(value))
    change_value = _RESEARCH_IMPLEMENT_TOPIC_RE.sub(" ", _NEGATION_RE.sub("", value))
    change = bool(_MUTATION_INTENT_RE.search(change_value)) and not install_probe
    if change:
        imperative = bool(_CHANGE_REQUEST_RE.search(change_value) or _CHANGE_CONSTRUCTION_RE.search(change_value))
        if not imperative and (
            _METHOD_QUESTION_RE.search(change_value) or _HOW_CHANGE_QUESTION_RE.search(change_value)
        ):
            return True
        return False
    if read or install_probe:
        return True
    return bool(_INFO_SUBJECT_RE.search(value))


def read_only_requested(text: str) -> bool:
    value = _PATH_TOKEN_RE.sub(" ", text or "")
    hinted = any(hint in value for hint in _READ_ONLY_HINTS_CN) or bool(_READ_ONLY_HINTS_EN.search(value))
    if not hinted:
        return False
    # "产品仓库只读参考" scopes read-only to that reference path; it must not
    # override an explicit write scope for this task's own output directory.
    if _WRITE_SCOPE_RE.search(value):
        return False
    return True


def needs_write(text: str, qa: bool, kind: str, workspace: bool) -> bool:
    if not workspace or qa or kind not in ("dev", "coding") or is_casual_chat(text):
        return False
    if is_research_brief(text):
        return False
    # An explicit output path always wins: "分析……并保存到 D:\out" is a write
    # task even though the prompt also says "分析/只读".
    if extract_output_targets(text, workspace):
        return True
    # A pure data/compute question is research, not a code change.
    if is_data_query(text):
        return False
    # Inspecting/understanding the server, repo or logs is read-only even though
    # it may need shell/file reads. Without this, the write gate kept nudging the
    # model to invent a code change after it had already answered the question.
    if is_information_request(text):
        return False
    return not read_only_requested(text)


_OUTPUT_HINT_RE = re.compile(
    # The path must sit in the same clause as the hint keyword: "输出…方案，开发项目的代码目录路径：D:\x"
    # used to register the code directory as a second deliverable.
    # ``gap`` is kept separately so a reference/previous-plan link can be
    # distinguished from a real destination.
    r"(?:输出|保存|写到|写入|生成|交付|放到|存到|放在|导出|output|save|write|deliver)"
    r"(?P<gap>[^\n，,。；;]{0,40}?)"
    r"(?P<path>(?:[A-Za-z]:[\\/]|/)[^\s\"'<>|，。；、）】]+)",
    re.I,
)

_CLAUSE_BREAK_RE = re.compile(r"[\n。；;]")
_OUTPUT_PROHIBIT_PREFIX_RE = re.compile(r"(?:严禁|禁止|不得|不可|不要|勿)\s*$")
_OUTPUT_READONLY_TAIL_RE = re.compile(
    r"只读|仅可只读|仅读|仅供(?:参考|阅读)|仅用于参考|reference\s+only|read[-\s]?only|"
    r"禁止修改|不得修改|严禁修改|forbidden\s+to\s+(?:write|modify)|do\s+not\s+(?:write|modify)",
    re.I,
)


def _output_target_is_readonly_reference(text: str, start: int, end: int, raw: str) -> bool:
    # Prohibition directly before the output verb: "严禁写入 <path>".
    prefix = text[max(0, start - 8) : start]
    if "，" not in prefix and "。" not in prefix and "；" not in prefix and _OUTPUT_PROHIBIT_PREFIX_RE.search(prefix):
        return True
    # Read-only annotation right after the path: "<path>（仅可只读参考其源码）".
    tail = text[end : end + 48]
    boundary = _CLAUSE_BREAK_RE.search(tail)
    if boundary:
        tail = tail[: boundary.start()]
    tail = tail.replace(raw, " ")
    return bool(_OUTPUT_READONLY_TAIL_RE.search(tail))

# A ``file:///`` URI in the same clause as an output verb is often a reference
# or a previous plan, not a destination. Bare local paths are treated less
# aggressively: "输出训练计划：D:\x" is a real output even though it says 计划.
_URI_REFERENCE_GAP_RE = re.compile(r"(参考|参照|仿照|沿用|风格|模板|已完成|已经完成|计划书|计划)", re.I)
_LOCAL_REFERENCE_GAP_RE = re.compile(r"(参考|参照|仿照|沿用|风格|模板|已完成|已经完成|计划书)", re.I)
_DESTINATION_GAP_RE = re.compile(
    r"(到|至|为|是|保存|输出|写入|写到|生成|交付|放到|存到|放在|导出|output|save|write|deliver)",
    re.I,
)
_DUPLICATE_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]+([A-Za-z]:[\\/].*)$")

_BUDGET_RE = re.compile(
    r"(?:总训练时间|总时间|合计|总共|total)[^\n。；;]{0,24}?"
    r"(?:不超过|≤|<=|最多|under|within)\s*(\d+(?:\.\d+)?)\s*(?:小时|h|hours?)",
    re.I,
)


def budget_contract(text: str) -> str:
    match = _BUDGET_RE.search(text or "")
    if not match:
        return ""
    hours = match.group(1)
    lines = [
        "\n\n# Hard task contract (must obey)",
        f"- The TOTAL training wall time for ALL targets combined must be <= {hours} hours. "
        "This is a total budget, not a per-model budget. The budget table's 合计 row must be <= the total.",
        "- If the sum exceeds the total, reduce parameters/data to the smallest viable sizes; never reinterpret the budget as per-model.",
        "- Start from the smallest viable model (aim for <=150M trainable params and <=2B tokens per target where the gate allows); only scale up when a named gate cannot be met. Cloud is the last resort.",
        "- Use one effective TFLOPS constant per card and include a self-check table whose 合计 equals the sum and is <= the total.",
    ]
    try:
        if float(hours) <= 60:
            lines.append(
                f"- With a {hours}h total across all targets, expect small models (roughly 40-120M trainable params "
                "and 0.5-1.5B tokens per target). If your plan is larger, it cannot fit the total; shrink it before writing."
            )
    except ValueError:
        pass
    return "\n".join(lines) + "\n"


_DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")

_DATE_PLACEHOLDER_TOKEN_RE = re.compile(r"\{([^{}]*)\}")
_DATE_MARKER_RE = re.compile(r"年|月|日|yyyy|yy|mm|dd", re.I)
_DATE_MARKERS = {
    "年": "%Y", "yyyy": "%Y", "yy": "%y",
    "月": "%m", "mm": "%m",
    "日": "%d", "dd": "%d",
}
_DATE_SEP_CHARS = set("-_./\\ ")
_DATE_WORD_TOKENS = {"date", "today", "当前日期", "今天", "日期", "当日", "年月日"}
_PERCENT_DATE_RUN_RE = re.compile(r"(?:%[Yymd])+(?:[\-_./\\](?:%[Yymd])+)*")


def _format_date_placeholder(body: str, now: datetime) -> str | None:
    """Render a date template such as ``年-月-日`` / ``YYYY-MM-DD`` to the date.

    Returns ``None`` when the token is not a pure date template, so unrelated
    ``{...}`` text in a path is left untouched.
    """
    text = (body or "").strip()
    if not text:
        return None
    if text.lower() in _DATE_WORD_TOKENS:
        return now.strftime("%Y-%m-%d")
    rendered: list[str] = []
    index = 0
    found = False
    while index < len(text):
        match = _DATE_MARKER_RE.match(text, index)
        if match:
            rendered.append(_DATE_MARKERS[match.group(0).lower()])
            found = True
            index = match.end()
            continue
        char = text[index]
        if char in _DATE_SEP_CHARS:
            rendered.append(char)
            index += 1
            continue
        return None
    return now.strftime("".join(rendered)) if found else None


def _expand_date_placeholders(value: str, now: datetime | None = None) -> str:
    """Expand ``{年-月-日}`` / ``{YYYY-MM-DD}`` / ``%Y-%m-%d`` to the current date.

    Users name an output directory like ``D:\\out\\{年-月-日}\\`` meaning "today's
    date". Reading the braces literally made a run fail: the agent created
    ``D:\\out\\2026-12-14\\index.html`` but the readiness check still looked for
    the literal ``D:\\out\\{年-月-日}`` folder and reported the deliverable as
    missing.
    """
    if not value or ("{" not in value and "%" not in value):
        return value
    moment = now or datetime.now()

    def render_token(match: re.Match[str]) -> str:
        rendered = _format_date_placeholder(match.group(1), moment)
        return rendered if rendered is not None else match.group(0)

    expanded = _DATE_PLACEHOLDER_TOKEN_RE.sub(render_token, value)

    def render_percent(match: re.Match[str]) -> str:
        rendered = match.group(0)
        for token, fmt in (("%Y", "%Y"), ("%y", "%y"), ("%m", "%m"), ("%d", "%d")):
            rendered = rendered.replace(token, moment.strftime(fmt))
        return rendered

    return _PERCENT_DATE_RUN_RE.sub(render_percent, expanded)


def _contains_date_placeholder(text: str) -> bool:
    if not text or ("{" not in text and "%" not in text):
        return False
    moment = datetime.now()
    for match in _DATE_PLACEHOLDER_TOKEN_RE.finditer(text):
        if _format_date_placeholder(match.group(1), moment) is not None:
            return True
    return bool(_PERCENT_DATE_RUN_RE.search(text))


def _normalize_output_target(raw: str) -> str | None:
    """Turn a matched path/URI into an absolute local path.

    Handles ``file:///D:/...`` and the ``e:///D:/...`` corruption produced when
    the ``e`` of ``file`` is mistaken for a drive letter. Windows drive paths
    are recognised explicitly because ``os.path.isabs`` does not treat them as
    absolute on POSIX. Date placeholders are expanded before the surrounding
    punctuation is trimmed so a trailing ``\\{年-月-日}`` still matches.
    """
    value = (raw or "").strip()
    if not value:
        return None
    value = _expand_date_placeholders(value).strip("'\"<>()[]{}，。；;、）】")
    if not value:
        return None
    if value.lower().startswith("file:///"):
        value = unquote(value[8:])
    duplicate = _DUPLICATE_DRIVE_RE.match(value)
    if duplicate:
        value = duplicate.group(1)
    if _DRIVE_PATH_RE.match(value):
        normalized = os.path.normpath(value.replace("/", "\\"))
        if len(normalized) > 3 and normalized.endswith(("\\", "/")):
            normalized = normalized.rstrip("\\/")
        return normalized
    return os.path.normpath(value) if os.path.isabs(value) else None


def extract_output_targets(text: str, workspace: str) -> list[str]:
    targets: list[str] = []
    source = text or ""
    for match in _OUTPUT_HINT_RE.finditer(source):
        gap = match.group("gap") or ""
        raw = (match.group("path") or "").strip()
        is_uri = raw.lower().startswith(("file:///", "e:///"))
        reference_re = _URI_REFERENCE_GAP_RE if is_uri else _LOCAL_REFERENCE_GAP_RE
        if reference_re.search(gap) and not _DESTINATION_GAP_RE.search(gap):
            # "参考/已完成/计划：" links point at prior artifacts, not outputs.
            continue
        if _output_target_is_readonly_reference(source, match.start(), match.end(), raw):
            # "严禁写入 <repo>（仅可只读参考）" is a read-only reference, not a deliverable.
            continue
        normalized = _normalize_output_target(raw)
        if normalized is None:
            continue
        full = os.path.normpath(normalized)
        if full not in targets:
            targets.append(full)
    return targets


_PROJECT_MARKER_FILES = ("package.json", "vite.config.js", "vite.config.ts", "vite.config.mjs")


def written_deliverable_targets(state: dict[str, Any], workspace: str) -> list[str]:
    """Project roots (or HTML files) this run actually wrote, for delivery audits.

    Used when ``output_targets`` is empty (e.g. the prompt gave a placeholder path).
    Falling back to the whole workspace can be a broad directory like D:\\Env, where
    web_audit scans unrelated pages and never inspects the artifact just built.
    """
    if not workspace:
        return []
    try:
        ws = os.path.realpath(workspace)
    except OSError:
        return []
    roots: list[str] = []
    html_files: list[str] = []
    seen: set[str] = set()
    for raw in state.get("written_paths") or []:
        try:
            text = str(raw)
            full = text if os.path.isabs(text) else os.path.join(workspace, text)
            full = os.path.abspath(full)
            if os.path.commonpath([full, ws]) != ws:
                continue
        except (TypeError, ValueError):
            continue
        project = ""
        directory = os.path.dirname(full)
        for _ in range(6):
            if any(os.path.isfile(os.path.join(directory, name)) for name in _PROJECT_MARKER_FILES):
                project = directory
                break
            parent = os.path.dirname(directory)
            if parent == directory or len(directory) <= len(ws):
                break
            directory = parent
        if project:
            key = os.path.normcase(project)
            if key not in seen:
                seen.add(key)
                roots.append(project)
        elif full.lower().endswith((".html", ".htm")):
            key = os.path.normcase(full)
            if key not in seen:
                seen.add(key)
                html_files.append(full)
    return roots or html_files


def _render_audit_urls(state: dict[str, Any], targets: list[str], workspace: str) -> list[str]:
    """Resolve the URLs a headless render probe should open for a web deliverable.

    Order: unified delivery resolution (deploy-info.json/runtime.json first,
    shell commands as fallback), then the built HTML (dist/index.html) as file://.
    """
    http_urls: list[str] = []
    try:
        resolved = delivery_mod.resolve_delivery(
            state.get("shell_calls") or [], workspace, targets or [], probe=False
        )
        access = resolved.get("access") or {}
        for url in [access.get("deploy_url"), *(access.get("previews") or []), *(access.get("all") or [])]:
            text = str(url or "")
            if text.lower().startswith("http") and text not in http_urls:
                http_urls.append(text)
    except Exception:
        pass
    file_urls: list[str] = []
    for target in targets or []:
        try:
            path = Path(target)
        except (TypeError, ValueError):
            continue
        if path.is_dir():
            for rel in ("dist/index.html", "web/dist/index.html", "index.html"):
                candidate = path / rel
                if candidate.is_file():
                    file_urls.append(candidate.as_uri())
                    break
        elif path.suffix.lower() in (".html", ".htm") and path.is_file():
            file_urls.append(path.as_uri())
    return list(dict.fromkeys(http_urls)) + list(dict.fromkeys(file_urls))
