"""Self-tests for the coding-harness optimization pass.

Covers: repoindex cache freshness + symbol recall, pytest collection-error repair,
unified test-command detection, transient tool retry, token-estimate fast path and
tool observability metrics.
"""
from __future__ import annotations

import asyncio
import os
import time

import pytest

from configs import configs as cfg
from core.contracts import ToolCall, ToolContext, ToolResult, ToolSpec
from core.tools import ToolRegistry
from harness import repoindex, repair
from tools import dev as dev_tools


# --------------------------------------------------------------------------- OPT-1
def test_repoindex_invalidates_cache_for_nested_edits_and_new_files(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    mod = pkg / "mod.py"
    mod.write_text("def alpha():\n    return 1\n", encoding="utf-8")

    idx = repoindex.get_index(str(tmp_path), fresh=True)
    assert "alpha" in {s["name"] for s in idx["symbols"]}

    # Same-size rewrite inside a nested directory: the workspace root mtime does
    # not change, so the old root-level fingerprint kept serving stale results.
    time.sleep(0.02)
    mod.write_text("def alpha():\n    return 9\n", encoding="utf-8")
    time.sleep(0.02)
    mod.write_text("def alpha():\n    return 1\n\ndef beta():\n    return 2\n", encoding="utf-8")
    idx2 = repoindex.get_index(str(tmp_path))
    assert "beta" in {s["name"] for s in idx2["symbols"]}

    (pkg / "extra.py").write_text("def gamma():\n    pass\n", encoding="utf-8")
    idx3 = repoindex.get_index(str(tmp_path))
    assert "gamma" in {s["name"] for s in idx3["symbols"]}

    (pkg / "extra.py").unlink()
    idx4 = repoindex.get_index(str(tmp_path))
    assert "gamma" not in {s["name"] for s in idx4["symbols"]}


def test_repoindex_cache_is_keyed_by_real_path(tmp_path):
    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    first = repoindex.get_index(str(tmp_path), fresh=True)
    # Equivalent spelling of the same directory must hit the same cache entry.
    second = repoindex.get_index(os.path.join(str(tmp_path), "."))
    assert second is first


def test_repoindex_fresh_build_still_works(tmp_path):
    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    fresh = repoindex.get_index(str(tmp_path), fresh=True)
    assert "alpha" in {s["name"] for s in fresh["symbols"]}


def test_repo_context_skips_container_workspace(tmp_path):
    from core import runtime

    for index in range(30):
        (tmp_path / f"dir{index}").mkdir()
    (tmp_path / "loose.txt").write_text("x", encoding="utf-8")
    assert runtime._workspace_is_container(str(tmp_path)) is True

    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}", encoding="utf-8")
    assert runtime._workspace_is_container(str(project)) is False


# --------------------------------------------------------------------------- OPT-2
def test_search_symbols_matches_naming_styles(tmp_path):
    (tmp_path / "a.py").write_text(
        "def rate_limit():\n    pass\n\nclass TokenBucket:\n    def refill(self):\n        pass\n",
        encoding="utf-8",
    )
    repoindex.get_index(str(tmp_path), fresh=True)
    for query in ("rate_limit", "rateLimit", "ratelimit", "RateLimit"):
        hits = [h["name"] for h in repoindex.search_symbols(str(tmp_path), query)]
        assert hits and hits[0] == "rate_limit", (query, hits)
    hits = {h["name"] for h in repoindex.search_symbols(str(tmp_path), "tokenBucket")}
    assert "TokenBucket" in hits
    # exact match ranks before prefix/substring matches
    assert repoindex.search_symbols(str(tmp_path), "TokenBucket")[0]["name"] == "TokenBucket"
    # unrelated query still returns nothing
    assert repoindex.search_symbols(str(tmp_path), "zzzNoSuchSymbol") == []


def test_search_symbols_keeps_kind_filter_and_limit(tmp_path):
    (tmp_path / "a.py").write_text(
        "class Runner:\n    def rate_limit(self):\n        pass\n\ndef rate_limit_all():\n    pass\n",
        encoding="utf-8",
    )
    repoindex.get_index(str(tmp_path), fresh=True)
    methods = repoindex.search_symbols(str(tmp_path), "rateLimit", kind="method")
    assert [m["name"] for m in methods] == ["Runner.rate_limit"]
    assert len(repoindex.search_symbols(str(tmp_path), "rate", limit=1)) == 1


# --------------------------------------------------------------------------- OPT-3
COLLECTION_ERROR_OUTPUT = """==================================== ERRORS ====================================
_________________ ERROR collecting tests/test_order.py _________________
tests/test_order.py:3: in <module>
    from app.order import create_order
E   ImportError: cannot import name 'create_order' from 'app.order'
=========================== short test summary info ============================
ERROR tests/test_order.py - ImportError: cannot import name 'create_order' from 'app.order'
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 0.35s
"""

MIXED_OUTPUT = """
FAILED tests/test_a.py::test_one - AssertionError: assert 1 == 2
________________________ test_one ________________________
tests/test_a.py:12: AssertionError
E   assert 1 == 2
ERROR tests/test_b.py - ModuleNotFoundError: No module named 'missing_dep'
ERROR tests/test_c.py::test_three - RuntimeError: boom
1 failed, 2 errors, 3 passed in 0.51s
"""


def test_parse_pytest_collection_error():
    parsed = repair.parse_pytest(COLLECTION_ERROR_OUTPUT)
    assert parsed["summary"] == {"failed": 0, "passed": 0, "errors": 1}
    assert len(parsed["failures"]) == 1
    failure = parsed["failures"][0]
    assert failure["node"] == "tests/test_order.py"
    assert failure["kind"] == "error"
    assert failure["exc"] == "ImportError"
    assert "tests/test_order.py:3" in failure["locations"]
    assert failure["asserts"]
    assert repair.failure_fingerprint(parsed["failures"])
    guidance = repair.repair_guidance(parsed["failures"], [])
    assert "test_order.py" in guidance
    assert "error" in guidance.lower()


def test_parse_pytest_mixed_failed_and_errors_summary():
    parsed = repair.parse_pytest(MIXED_OUTPUT)
    assert parsed["summary"]["failed"] == 1
    assert parsed["summary"]["errors"] == 2
    assert parsed["summary"]["passed"] == 3
    nodes = [f["node"] for f in parsed["failures"]]
    assert nodes == [
        "tests/test_a.py::test_one",
        "tests/test_b.py",
        "tests/test_c.py::test_three",
    ]
    assert parsed["failures"][1]["kind"] == "error"
    assert parsed["failures"][1]["exc"] == "ModuleNotFoundError"
    assert parsed["failures"][0]["exc"] == "AssertionError"


async def _noop_emit(*args, **kwargs):
    return None


def _repair_runtime():
    from core.runtime import AgentRuntime

    runtime = AgentRuntime.__new__(AgentRuntime)
    emitted = []

    async def fake_emit(session_id, event_type, payload=None, run_id=""):
        emitted.append((session_id, event_type, payload or {}, run_id))

    runtime.emit = fake_emit
    return runtime, emitted


def test_repair_after_tests_triggers_on_failing_shell_output():
    import asyncio
    from core.contracts import ToolCall, ToolResult

    runtime, emitted = _repair_runtime()
    messages: list[dict] = []
    state = {"repair_fingerprints": {}}
    call = ToolCall(call_id="c1", name="run_shell", arguments={"command": "python -m pytest -q"})
    # run_shell returns ok=True even for a non-zero exit; the failure is in the text.
    results = {
        "c1": ToolResult(
            call_id="c1",
            name="run_shell",
            ok=True,
            result="$ python -m pytest -q\n[exit 1]\nFAILED tests/test_a.py::test_b - AssertionError: 1 != 2\n1 failed, 1 passed in 0.1s",
        )
    }
    asyncio.run(runtime._repair_after_tests({"id": "s", "workspace": ""}, [call], results, messages, "r", state))
    assert len(messages) == 1
    assert "[repair loop]" in messages[0]["content"]
    assert "test_b" in messages[0]["content"]
    assert emitted and emitted[0][1] == "repair.loop"
    # second identical failure escalates the guidance
    asyncio.run(runtime._repair_after_tests({"id": "s", "workspace": ""}, [call], results, messages, "r", state))
    assert len(messages) == 2
    assert "repeated" in messages[-1]["content"].lower()


def test_repair_after_tests_triggers_on_collection_error():
    import asyncio
    from core.contracts import ToolCall, ToolResult

    runtime, emitted = _repair_runtime()
    messages: list[dict] = []
    state = {"repair_fingerprints": {}}
    call = ToolCall(call_id="c2", name="run_shell", arguments={"command": "python -m pytest -q"})
    results = {
        "c2": ToolResult(
            call_id="c2",
            name="run_shell",
            ok=True,
            result="$ python -m pytest -q\n[exit 2]\n" + COLLECTION_ERROR_OUTPUT,
        )
    }
    asyncio.run(runtime._repair_after_tests({"id": "s", "workspace": ""}, [call], results, messages, "r", state))
    assert len(messages) == 1
    assert "test_order.py" in messages[0]["content"]
    assert emitted and emitted[0][1] == "repair.loop"


def test_repair_after_tests_silent_on_green_run():
    import asyncio
    from core.contracts import ToolCall, ToolResult

    runtime, emitted = _repair_runtime()
    messages: list[dict] = []
    state = {"repair_fingerprints": {}}
    call = ToolCall(call_id="c3", name="run_shell", arguments={"command": "python -m pytest -q"})
    results = {
        "c3": ToolResult(call_id="c3", name="run_shell", ok=True, result="$ python -m pytest -q\n[exit 0]\n5 passed in 0.2s")
    }
    asyncio.run(runtime._repair_after_tests({"id": "s", "workspace": ""}, [call], results, messages, "r", state))
    assert messages == []
    assert emitted == []


def test_test_digest_block_includes_collection_errors():
    block = dev_tools._test_digest_block("", COLLECTION_ERROR_OUTPUT)
    assert "[structured test failure digest]" in block
    assert "1 errors" in block
    assert "test_order.py" in block


# --------------------------------------------------------------------------- OPT-4
@pytest.mark.parametrize(
    "command",
    [
        "python -m pytest -q",
        "pytest tests/ -x",
        "py.test -q",
        "python -m unittest discover",
        "nosetests tests",
        "tox -e py",
        "nox -s tests",
        "npx jest --runInBand",
        "npx vitest run",
        "mocha test/**/*.js",
        "jasmine",
        "karma start --single-run",
        "node --test",
        "deno test",
        "npx playwright test",
        "npm test",
        "npm run test",
        "npm t",
        "pnpm test",
        "pnpm run test:unit",
        "yarn test",
        "yarn run test",
        "bun test",
        "go test ./...",
        "cargo test",
        "cargo nextest run",
        "mvn -q test",
        "gradle test",
        "gradlew test --info",
        "dotnet test",
        "phpunit",
        "rspec spec/",
        "mix test",
        "ctest --output-on-failure",
        "flutter test",
        "swift test",
    ],
)
def test_is_test_command_recognises_runners_consistently(command):
    assert repair.is_test_command(command) is True
    assert dev_tools.is_test_command(command) is True


@pytest.mark.parametrize(
    "command",
    [
        "npm run build",
        "npm install",
        "pnpm install",
        "git status",
        "python app.py",
        "python manage.py migrate",
        "cat tox.ini",
        "echo latest",
        "gradle build",
        "mvn package",
        "",
    ],
)
def test_is_test_command_ignores_non_test_commands(command):
    assert repair.is_test_command(command) is False
    assert dev_tools.is_test_command(command) is False


# --------------------------------------------------------------------------- OPT-5
def _registry_with_handler(handler, *, name="flaky_tool", readonly=True, side_effect="none"):
    registry = ToolRegistry()
    spec = ToolSpec(name=name, description="test tool", readonly=readonly, side_effect=side_effect)
    registry.register(spec, handler)
    return registry


def _call(name="flaky_tool"):
    return ToolCall(call_id="c1", name=name, arguments={})


def test_tool_registry_retries_transient_permission_error_once():
    attempts = {"n": 0}

    def flaky(ctx, args):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise PermissionError("file is being used by another process")
        return "ok"

    registry = _registry_with_handler(flaky)
    result = asyncio.run(registry.execute(_call(), ToolContext(runtime=None, session={}, workspace=".")))
    assert result.ok is True
    assert result.result == "ok"
    assert result.attempts == 2
    assert attempts["n"] == 2


def test_tool_registry_retries_async_transient_error():
    attempts = {"n": 0}

    async def flaky(ctx, args):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise BlockingIOError("resource temporarily unavailable")
        return "async-ok"

    registry = _registry_with_handler(flaky)
    result = asyncio.run(registry.execute(_call(), ToolContext(runtime=None, session={}, workspace=".")))
    assert result.ok is True
    assert result.result == "async-ok"
    assert result.attempts == 2


def test_tool_registry_bounds_transient_retries():
    attempts = {"n": 0}

    def always_locked(ctx, args):
        attempts["n"] += 1
        raise PermissionError("still locked")

    registry = _registry_with_handler(always_locked)
    result = asyncio.run(registry.execute(_call(), ToolContext(runtime=None, session={}, workspace=".")))
    assert result.ok is False
    assert result.attempts == 1 + cfg.TOOL_RETRY_ATTEMPTS
    assert attempts["n"] == 1 + cfg.TOOL_RETRY_ATTEMPTS
    assert "PermissionError" in (result.error or "")


def test_tool_registry_does_not_retry_deterministic_errors():
    attempts = {"n": 0}

    def broken(ctx, args):
        attempts["n"] += 1
        raise ValueError("old snippet not found")

    registry = _registry_with_handler(broken)
    result = asyncio.run(registry.execute(_call(), ToolContext(runtime=None, session={}, workspace=".")))
    assert result.ok is False
    assert result.attempts == 1
    assert attempts["n"] == 1


def test_tool_registry_does_not_retry_irreversible_tools():
    attempts = {"n": 0}

    def locked(ctx, args):
        attempts["n"] += 1
        raise PermissionError("locked")

    registry = _registry_with_handler(locked, side_effect="irreversible")
    result = asyncio.run(registry.execute(_call(), ToolContext(runtime=None, session={}, workspace=".")))
    assert result.ok is False
    assert result.attempts == 1
    assert attempts["n"] == 1


def test_tool_result_attempts_defaults_to_one():
    assert ToolResult(call_id="c", name="t", ok=True).attempts == 1


def test_tool_end_event_reports_attempts():
    from types import SimpleNamespace

    from core.contracts import PolicyDecision
    from core.runtime import AgentRuntime

    attempts = {"n": 0}

    def flaky(ctx, args):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise PermissionError("briefly locked")
        return "done"

    registry = _registry_with_handler(flaky)
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tools = registry
    runtime.harness = SimpleNamespace(snapshots=None)
    emitted = []

    async def fake_emit(session_id, event_type, payload=None, run_id=""):
        emitted.append((event_type, payload or {}))

    class _Storage:
        async def get_session(self, session_id):
            return None

    class _Policy:
        async def authorize(self, spec, session):
            return PolicyDecision(allowed=True)

    runtime.emit = fake_emit
    runtime.storage = _Storage()
    runtime.policy = _Policy()
    session = {"id": "s1", "workspace": ".", "gate_mode": "allow_all"}
    state = {"run_id": "r1", "total_steps": 1}
    result = asyncio.run(runtime._execute_one(session, _call(), "r1", state))
    assert result.ok is True
    assert result.attempts == 2
    end = [payload for event_type, payload in emitted if event_type == "tool.end"]
    assert end and end[0]["attempts"] == 2 and end[0]["ok"] is True


# --------------------------------------------------------------------------- OPT-6
def _reference_estimate_tokens(messages):
    total = 0
    for message in messages:
        content = message.get("content") or ""
        if isinstance(content, list):
            content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
        ascii_count = sum(1 for char in content if ord(char) < 128)
        total += ascii_count // 4 + (len(content) - ascii_count) + 8
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            total += len(function.get("arguments") or "") // 4 + 12
    return total


def test_estimate_tokens_matches_reference_formula():
    from core import context

    samples = [
        [{"role": "user", "content": "plain ascii text " * 50}],
        [{"role": "user", "content": "中文内容，混合 ascii 123 与标点。" * 40}],
        [{"role": "user", "content": "emoji 🚀 与 cjk 混合 " * 30}],
        [{"role": "user", "content": ""}],
        [{"role": "user", "content": [{"type": "text", "text": "part-a "}, {"type": "text", "text": "中文"}]}],
        [
            {
                "role": "assistant",
                "content": "calling tools",
                "tool_calls": [{"function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}],
            },
            {"role": "tool", "tool_call_id": "1", "content": "x" * 333},
        ],
    ]
    for messages in samples:
        assert context.estimate_tokens(messages) == _reference_estimate_tokens(messages)


def test_estimate_tokens_fast_path_beats_per_char_loop():
    from core import context

    text = ("def foo(x):\n    return x + 1\n" * 4000) + ("中文注释内容，用于测试 token 估算。\n" * 3000)
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": text},
        {"role": "tool", "tool_call_id": "1", "content": text},
    ]
    fast_ms, ref_ms = [], []
    for _ in range(5):
        t0 = time.perf_counter()
        context.estimate_tokens(messages)
        fast_ms.append(time.perf_counter() - t0)
        t0 = time.perf_counter()
        _reference_estimate_tokens(messages)
        ref_ms.append(time.perf_counter() - t0)
    # The fast path must be clearly faster than the reference loop, not just equal.
    assert min(fast_ms) * 2 < min(ref_ms)


# --------------------------------------------------------------------------- OPT-7
def test_tool_stats_aggregates_events_and_api(client):
    import main

    session = client.post("/api/sessions", json={"kind": "general", "title": "tool stats"}).json()["data"]
    session_id = session["id"]

    async def seed():
        storage = main.harness.storage
        events = [
            ("read_file", True, 40, 1),
            ("read_file", True, 60, 1),
            ("read_file", False, 120, 1),
            ("read_file", True, 200, 2),   # rescued by one retry
            ("edit_file", True, 30, 1),
            ("edit_file", False, 90, 3),   # failed after two retries
        ]
        for tool, ok, ms, attempts in events:
            await storage.append_event(
                session_id,
                "tool.end",
                {"call_id": tool + "-" + str(ms), "tool": tool, "ok": ok, "ms": ms,
                 "summary": "", "error": "" if ok else "boom", "attempts": attempts},
                "run-test",
            )

    asyncio.run(seed())
    body = client.get(f"/api/usage/tools?session_id={session_id}").json()
    assert body["code"] == 200
    stats = body["data"]
    assert stats["session_id"] == session_id
    assert stats["total_calls"] == 6
    assert stats["total_failures"] == 2
    assert stats["total_retries"] == 3  # (2-1) + (3-1)
    by_tool = {item["tool"]: item for item in stats["tools"]}
    read = by_tool["read_file"]
    assert read["calls"] == 4 and read["failures"] == 1 and read["retries"] == 1
    assert read["max_ms"] == 200.0
    assert read["avg_ms"] == 105.0
    assert read["p95_ms"] == 200.0
    edit = by_tool["edit_file"]
    assert edit["calls"] == 2 and edit["failures"] == 1 and edit["retries"] == 2
    assert edit["avg_ms"] == 60.0 and edit["max_ms"] == 90.0
    # tools sorted by call count desc
    assert stats["tools"][0]["tool"] == "read_file"


def test_tool_stats_empty_and_limit_scoping(client):
    body = client.get("/api/usage/tools?session_id=no-such-session").json()
    assert body["code"] == 200
    assert body["data"]["total_calls"] == 0
    assert body["data"]["tools"] == []

    import main

    session = client.post("/api/sessions", json={"kind": "general", "title": "tool stats limit"}).json()["data"]
    session_id = session["id"]

    async def seed():
        for index in range(5):
            await main.harness.storage.append_event(
                session_id,
                "tool.end",
                {"call_id": f"c{index}", "tool": "grep_search", "ok": True, "ms": 10 * (index + 1), "attempts": 1},
                "run-test",
            )

    asyncio.run(seed())
    limited = client.get(f"/api/usage/tools?session_id={session_id}&limit=2").json()["data"]
    assert limited["events_scanned"] == 2
    assert limited["total_calls"] == 2
    assert limited["tools"][0]["max_ms"] == 50.0


# --------------------------------------------------------------------------- OPT-8
def _ctx(workspace):
    return ToolContext(runtime=None, session={"id": "t"}, workspace=str(workspace))


def test_edit_file_preserves_lf_line_endings(tmp_path):
    target = tmp_path / "lf.py"
    target.write_bytes(b"def a():\n    return 1\n\ndef b():\n    return 2\n")
    out = dev_tools.edit_file(_ctx(tmp_path), {"path": "lf.py", "old": "def b():\n    return 2", "new": "def b():\n    return 3"})
    assert "replaced 1" in out
    raw = target.read_bytes()
    assert b"\r\n" not in raw
    assert b"return 3" in raw


def test_edit_file_preserves_crlf_with_lf_snippet(tmp_path):
    target = tmp_path / "crlf.py"
    target.write_bytes(b"def a():\r\n    return 1\r\n\r\ndef b():\r\n    return 2\r\n")
    out = dev_tools.edit_file(
        _ctx(tmp_path),
        {"path": "crlf.py", "old": "def b():\n    return 2\n", "new": "def b():\n    return 3\n"},
    )
    assert "replaced 1" in out
    raw = target.read_bytes()
    assert raw.count(b"\r\n") == 5
    assert b"\r\r" not in raw
    assert raw.replace(b"\r\n", b"").find(b"\n") == -1  # no bare LF left behind
    assert b"return 3" in raw


def test_edit_file_accepts_crlf_snippet_on_lf_file(tmp_path):
    target = tmp_path / "lf2.py"
    target.write_bytes(b"def b():\n    return 2\n")
    out = dev_tools.edit_file(
        _ctx(tmp_path),
        {"path": "lf2.py", "old": "def b():\r\n    return 2\r\n", "new": "def b():\r\n    return 3\r\n"},
    )
    assert "replaced 1" in out
    assert target.read_bytes() == b"def b():\n    return 3\n"


def test_edit_file_still_rejects_ambiguous_missing_and_supports_replace_all(tmp_path):
    target = tmp_path / "dup.py"
    target.write_bytes(b"x = 1\nx = 1\n")
    with pytest.raises(ValueError) as excinfo:
        dev_tools.edit_file(_ctx(tmp_path), {"path": "dup.py", "old": "x = 1", "new": "x = 2"})
    assert "matched 2 places" in str(excinfo.value)
    out = dev_tools.edit_file(
        _ctx(tmp_path), {"path": "dup.py", "old": "x = 1", "new": "x = 2", "replace_all": True}
    )
    assert "replaced 2" in out
    assert target.read_bytes() == b"x = 2\nx = 2\n"
    with pytest.raises(ValueError) as excinfo:
        dev_tools.edit_file(_ctx(tmp_path), {"path": "dup.py", "old": "no such snippet", "new": "y"})
    assert "old snippet not found" in str(excinfo.value)
