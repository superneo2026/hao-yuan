"""Self-tests for the no-progress guard / shell guard / web-audit fixes.

Covers:
  A. windowed over-read budget + new non-read fingerprints count as progress
  B. successful build/install/verify commands and writes count as progress
  C. Windows CLI switches (/b /n /t /inheritance:r /T) are not treated as POSIX paths
  D. accurate no-progress reasons; a run that already wrote work finishes as done
  E. web_audit flags hidden-by-default reveal animations that depend on a one-shot query
  F. the delivery web-audit fallback inspects files written this run, not the broad workspace
"""
from __future__ import annotations

import json
import os
import time

import pytest

from core import outcome as outcome_mod
from tools import dev as dev_tools


def _tool_call(call_id: str, name: str, args: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


def _assistant_event(calls=None, content=""):
    return {
        "type": "message",
        "message": {
            "role": "assistant",
            "content": content,
            "tool_calls": list(calls or []),
        },
        "usage": {},
        "provider": "mock",
        "model": "mock",
        "fallbacks": [],
        "finish_reason": "tool_calls" if calls else "stop",
    }


def _wait_status(client, session_id, statuses=("done", "error"), timeout=40.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        session = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        last = session
        if session["status"] in statuses:
            return session
        time.sleep(0.05)
    raise AssertionError(f"session did not reach {statuses}: {last}")


def _run_fake_session(client, monkeypatch, workspace, title, message, steps, timeout=40.0):
    from core.harness import harness_instance

    state = {"calls": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        state["calls"] += 1
        index = state["calls"]
        yield steps(index, messages)

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": title,
            "workspace": str(workspace),
            "provider": "mock",
            "model": "mock-deterministic",
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": message})
    final = _wait_status(client, session["id"], timeout=timeout)
    events, after = [], 0
    for _ in range(20):
        page = client.get(
            f"/api/sessions/{session['id']}/events", params={"after_id": after, "limit": 2000}
        ).json().get("data") or []
        if not page:
            break
        events.extend(page)
        after = page[-1]["id"]
        if len(page) < 2000:
            break
    return final, events


# --------------------------------------------------------------------------- POINT-A
def test_overread_file_does_not_disable_progress_for_new_commands(client, tmp_path, monkeypatch):
    """After one file is over-read, fresh non-read commands must still count as progress."""
    workspace = tmp_path / "ws_a"
    workspace.mkdir()
    (workspace / "big.txt").write_text("\n".join(f"line {i}" for i in range(1, 200)), encoding="utf-8")

    def steps(index, messages):
        if index <= 9:
            return _assistant_event([
                _tool_call(f"c{index}", "read_range", {"path": "big.txt", "start": index, "end": index + 4})
            ])
        if index <= 15:
            return _assistant_event([_tool_call(f"c{index}", "run_shell", {"command": f"echo unique-{index}"})])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(
        client, monkeypatch, workspace, "overread then new cmds", "查看工作区并汇报", steps
    )
    nudges = [e for e in events if e["type"] == "no_progress.nudge"]
    assert nudges == [], f"fresh commands after an over-read must not trigger nudges: {nudges}"
    assert final["status"] == "done"


# --------------------------------------------------------------------------- POINT-B
def test_is_build_command_recognises_build_and_install_runners():
    positives = [
        "npm install --no-audit --no-fund",
        "npm run build",
        "npm ci",
        "pnpm build",
        "yarn build",
        "bun install",
        "vite build",
        "cargo build --release",
        "go build ./...",
        "dotnet build",
        "mvn -q package",
        "gradle build",
        "gradlew assembleDebug",
        "python -m build",
        "pip install requests",
    ]
    negatives = ["npm test", "npm run dev", "git status", "echo build", "python app.py", ""]
    for command in positives:
        assert outcome_mod.is_build_command(command) is True, command
    for command in negatives:
        assert outcome_mod.is_build_command(command) is False, command


def test_shell_progress_requires_exit_zero_and_a_build_or_verification_command():
    from core.runtime import shell_progress

    ok_verify = "$ python -m pytest -q\n[exit 0]\n3 passed in 0.2s"
    fail_verify = "$ python -m pytest -q\n[exit 1]\n1 failed in 0.2s"
    assert shell_progress("python -m pytest -q", ok_verify) is True
    assert shell_progress("python -m pytest -q", fail_verify) is False
    assert shell_progress("npm run build", "$ npm run build\n[exit 0]\nbuilt") is True
    assert shell_progress("npm run build", "$ npm run build\n[exit 2]\nerror") is False
    assert shell_progress("echo hi", "$ echo hi\n[exit 0]\nhi") is False
    assert shell_progress("echo hi", "$ echo hi\n[timeout after 5s]") is False


def test_successful_verification_command_counts_as_progress_even_when_repeated(client, tmp_path, monkeypatch):
    """Re-running a succeeding build/verify command is progress, not a stall."""
    from core import runtime as runtime_mod

    monkeypatch.setattr(runtime_mod, "REPEAT_TOOL_LIMIT", 50)
    workspace = tmp_path / "ws_b"
    workspace.mkdir()
    (workspace / "a.txt").write_text("hello\n", encoding="utf-8")

    def steps(index, messages):
        if index <= 8:
            return _assistant_event([
                _tool_call(f"b{index}", "run_shell", {"command": 'python -c "print(1)"'})
            ])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(
        client, monkeypatch, workspace, "repeated verify progress", "检查环境并汇报", steps
    )
    assert [e for e in events if e["type"] == "no_progress.nudge"] == []
    assert final["status"] == "done"


def test_successful_build_command_counts_as_progress(client, tmp_path, monkeypatch):
    from core import runtime as runtime_mod

    monkeypatch.setattr(runtime_mod, "REPEAT_TOOL_LIMIT", 50)
    monkeypatch.setattr(outcome_mod, "is_build_command", lambda command: "my-build" in (command or ""))
    workspace = tmp_path / "ws_b2"
    workspace.mkdir()

    def steps(index, messages):
        if index <= 8:
            return _assistant_event([
                _tool_call(f"b{index}", "run_shell", {"command": "echo my-build"})
            ])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(
        client, monkeypatch, workspace, "build progress", "构建并汇报", steps
    )
    assert [e for e in events if e["type"] == "no_progress.nudge"] == []
    assert final["status"] == "done"


def test_markdown_write_counts_as_progress(client, tmp_path, monkeypatch):
    """Editing a non-code deliverable (.md) must reset the no-progress streak.

    The content alternates between two values so every step really changes the
    file, while steps 3+ reuse an already-seen tool-call fingerprint (not new work).
    """
    from core import runtime as runtime_mod

    monkeypatch.setattr(runtime_mod, "REPEAT_TOOL_LIMIT", 50)
    workspace = tmp_path / "ws_b3"
    workspace.mkdir()
    variants = {
        "a": _tool_call("w1", "write_file", {"path": "NOTES.md", "content": "# Notes\n\nalpha\n"}),
        "b": _tool_call("w1", "write_file", {"path": "NOTES.md", "content": "# Notes\n\nbeta\n"}),
    }

    def steps(index, messages):
        if index <= 8:
            return _assistant_event([variants["a" if index % 2 else "b"]])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(
        client, monkeypatch, workspace, "md write progress", "写一份笔记", steps
    )
    assert [e for e in events if e["type"] == "no_progress.nudge"] == []
    assert final["status"] == "done"
    assert (workspace / "NOTES.md").is_file()


# --------------------------------------------------------------------------- POINT-C
@pytest.mark.skipif(os.name != "nt", reason="Windows CLI switch handling")
def test_windows_cli_switches_are_not_treated_as_peer_escapes(tmp_path):
    from core.contracts import ToolContext

    base = tmp_path
    ws = base / "haoyuan" / "TS"
    peer = base / "opencode" / "TS"
    ws.mkdir(parents=True)
    peer.mkdir(parents=True)
    (peer / "secret.txt").write_text("PEER-SECRET", encoding="utf-8")
    (ws / "hello.txt").write_text("hi\n", encoding="utf-8")

    allowed = [
        "date /t && time /t",
        "dir /b",
        'dir /b /s "src"',
        f'icacls "{ws}" /inheritance:r /grant:r "u:(OI)(CI)F" /T /C',
        'findstr /n /r "src=\\"/assets" dist\\index.html & echo --- & dir /b',
        "python -c \"import pathlib; p=pathlib.Path('src')/'main.py'; print(p)\"",
        'node -e "const m = s.matchAll(/([.#][a-z]+)/g)"',
        'tasklist /FI "PID eq 1234"',
        "cmd /c echo done",
    ]
    for command in allowed:
        dev_tools._guard_shell_escape(command, ws)  # must not raise

    blocked = [
        "copy ..\\opencode\\TS\\secret.txt .",
        f"type {peer}\\secret.txt",
        "python -c \"print(open('../opencode/TS/secret.txt').read())\"",
        f"DST={peer}; copy a.txt $DST\\",
    ]
    for command in blocked:
        with pytest.raises(ValueError) as excinfo:
            dev_tools._guard_shell_escape(command, ws)
        assert "workspace policy" in str(excinfo.value)

    # End-to-end through run_shell: /b must run instead of being rejected.
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(ws))
    out = dev_tools.run_shell(ctx, {"command": "dir /b"})
    assert "[exit 0]" in out
    assert "hello.txt" in out


# --------------------------------------------------------------------------- POINT-D
def test_no_progress_reason_repeated_identical_tool_calls(client, tmp_path, monkeypatch):
    workspace = tmp_path / "ws_d1"
    workspace.mkdir()
    (workspace / "ref.txt").write_text("ref\n", encoding="utf-8")

    def steps(index, messages):
        if index <= 30:
            return _assistant_event([
                _tool_call(f"r{index}", "read_range", {"path": "ref.txt", "start": 1, "end": 1})
            ])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(client, monkeypatch, workspace, "repeat reason", "看看文件", steps)
    blob = (final.get("error") or "") + " " + " ".join(
        str((e.get("payload") or {}).get("text") or "") for e in events if e["type"] in ("task.summary", "done")
    )
    assert "no progress" in blob
    assert "repeated identical tool calls" in blob


def test_no_progress_reason_stalled_without_new_artifacts(client, tmp_path, monkeypatch):
    """Varying reads of one over-used file are not 'repeated identical' calls."""
    workspace = tmp_path / "ws_d2"
    workspace.mkdir()
    (workspace / "big.txt").write_text("\n".join(f"line {i}" for i in range(1, 300)), encoding="utf-8")

    def steps(index, messages):
        if index <= 30:
            return _assistant_event([
                _tool_call(f"v{index}", "read_range", {"path": "big.txt", "start": index, "end": index + 1})
            ])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(client, monkeypatch, workspace, "stalled reason", "看看文件", steps)
    blob = (final.get("error") or "") + " " + " ".join(
        str((e.get("payload") or {}).get("text") or "") for e in events if e["type"] in ("task.summary", "done")
    )
    assert "stalled without new files, builds or tool results" in blob
    assert "repeated identical tool calls" not in blob


def test_written_work_without_output_target_finishes_done(client, tmp_path, monkeypatch):
    workspace = tmp_path / "ws_d3"
    workspace.mkdir()
    (workspace / "ref.txt").write_text("ref\n", encoding="utf-8")
    write = _tool_call("w1", "write_file", {"path": "NOTES.md", "content": "# Notes\n\nhello\n"})

    def steps(index, messages):
        if index == 1:
            return _assistant_event([write])
        if index <= 15:
            return _assistant_event([
                _tool_call(f"r{index}", "read_range", {"path": "ref.txt", "start": 1, "end": 1})
            ])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(client, monkeypatch, workspace, "written work done", "整理一份笔记", steps)
    done_events = [e for e in events if e["type"] == "done"]
    summaries = [str((e.get("payload") or {}).get("summary") or "") for e in done_events]
    assert final["status"] == "done"
    assert any(s.startswith("deliverable created:") for s in summaries), summaries
    assert all("repeated identical" not in s for s in summaries)
    assert (workspace / "NOTES.md").is_file()


# --------------------------------------------------------------------------- POINT-E
def _seed_reveal_site(root, *, router=True, per_element=False, css_fallback=False, same_file=False):
    (root / "src" / "styles").mkdir(parents=True, exist_ok=True)
    (root / "src" / "views").mkdir(parents=True, exist_ok=True)
    css = ".reveal { opacity: 0; transform: translateY(22px); }\n.reveal.is-visible { opacity: 1; }\n"
    if css_fallback:
        css += "@media (scripting: none) { .reveal { opacity: 1; } }\n"
    (root / "src" / "styles" / "main.css").write_text(css, encoding="utf-8")
    (root / "src" / "router.js").write_text(
        "import { createRouter, createWebHashHistory } from 'vue-router'\n"
        "export default createRouter({ history: createWebHashHistory(), routes: [] })\n",
        encoding="utf-8",
    )
    home_cls = "kpis" if same_file else "kpis reveal"
    (root / "src" / "views" / "Home.vue").write_text(
        f'<template><section id="m"><div class="{home_cls}">x</div></section></template>\n',
        encoding="utf-8",
    )
    if per_element:
        app = (
            "<template><section><div class=\"reveal\" ref=\"box\">x</div></section></template>\n"
            "<script setup>\nimport { ref, onMounted } from 'vue'\nconst box = ref(null)\n"
            "onMounted(() => { const o = new IntersectionObserver((es) => es.forEach(e => e.target.classList.add('is-visible')));"
            " if (box.value) o.observe(box.value) })\n</script>\n"
        )
    elif same_file:
        app = (
            "<template><section id=\"top\"><div class=\"reveal\">x</div></section></template>\n"
            "<script setup>\nimport { onMounted } from 'vue'\n"
            "onMounted(() => { const els = document.querySelectorAll('.reveal');"
            " els.forEach(el => el.classList.add('is-visible')) })\n</script>\n"
        )
    else:
        app = (
            "<template><router-view /></template>\n"
            "<script setup>\nimport { onMounted } from 'vue'\n"
            "onMounted(() => { const els = document.querySelectorAll('.reveal');"
            " const o = new IntersectionObserver((es) => es.forEach(e => e.target.classList.add('is-visible')));"
            " els.forEach(el => o.observe(el)) })\n</script>\n"
        )
    (root / "src" / "App.vue").write_text(app, encoding="utf-8")
    (root / "index.html").write_text(
        '<!doctype html><html><head><meta name="viewport" content="width=device-width">'
        '<link rel="stylesheet" href="./src/styles/main.css"></head>'
        '<body><div id="app"></div><script type="module" src="./src/main.js"></script></body></html>',
        encoding="utf-8",
    )


def _audit_site(root):
    from core.contracts import ToolContext

    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(root))
    return dev_tools.web_audit(ctx, {"path": str(root)})


def test_web_audit_flags_hidden_reveal_relying_on_one_shot_query(tmp_path):
    site = tmp_path / "site"
    _seed_reveal_site(site)
    report = _audit_site(site)
    assert "hidden-by-default class '.reveal'" in report
    assert "document.querySelector" in report
    assert "App.vue" in report
    assert "Home.vue" in report
    assert "router" in report.lower()


def test_web_audit_accepts_per_element_reveal(tmp_path):
    site = tmp_path / "site_ref"
    _seed_reveal_site(site, per_element=True)
    report = _audit_site(site)
    assert "hidden-by-default class" not in report


def test_web_audit_accepts_explicit_no_js_css_fallback(tmp_path):
    site = tmp_path / "site_fallback"
    _seed_reveal_site(site, css_fallback=True)
    report = _audit_site(site)
    assert "hidden-by-default class" not in report


def test_web_audit_ignores_hidden_class_when_query_and_usage_share_the_file(tmp_path):
    site = tmp_path / "site_same"
    _seed_reveal_site(site, same_file=True)
    report = _audit_site(site)
    assert "hidden-by-default class" not in report


# --------------------------------------------------------------------------- POINT-F
def test_written_deliverable_targets_prefers_project_roots(tmp_path):
    from core.runtime import written_deliverable_targets

    ws = tmp_path / "ws"
    project = ws / "site" / "web"
    (project / "src").mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    vue = project / "src" / "App.vue"
    vue.write_text("<template/>", encoding="utf-8")
    notes = ws / "notes"
    notes.mkdir()
    note = notes / "plan.html"
    note.write_text("<html></html>", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    state = {"written_paths": [str(vue), str(note), str(outside / "x.vue")]}
    assert written_deliverable_targets(state, str(ws)) == [str(project)]
    assert written_deliverable_targets({"written_paths": [str(note)]}, str(ws)) == [str(note)]
    assert written_deliverable_targets({"written_paths": []}, str(ws)) == []


def test_delivery_web_audit_uses_written_project_instead_of_broad_workspace(client, tmp_path):
    from core.harness import harness_instance

    ws = tmp_path / "broad"
    ws.mkdir()
    for index in range(24):
        (ws / f"misc{index}.txt").write_text("x", encoding="utf-8")
    (ws / "ok.css").write_text(":root{--a:#fff}\n@media(max-width:1px){body{color:red}}\n", encoding="utf-8")
    # A perfect decoy page at the broad workspace root: auditing it would find nothing.
    (ws / "index.html").write_text(
        '<!doctype html><html><head><meta name="viewport" content="width=device-width">'
        '<link rel="stylesheet" href="./ok.css"><title>t</title></head>'
        '<body><header><nav><a href="#s">s</a></nav></header><main><h1>t</h1>'
        '<section id="s">' + ("content " * 80) + "</section></main></body></html>",
        encoding="utf-8",
    )
    project = ws / "site" / "web"
    (project / "src" / "views").mkdir(parents=True)
    (project / "src" / "styles").mkdir(parents=True)
    (project / "package.json").write_text('{"scripts":{"build":"vite build"}}', encoding="utf-8")
    (project / "index.html").write_text(
        '<!doctype html><html><head><meta name="viewport" content="width=device-width">'
        '<link rel="stylesheet" href="./src/styles/main.css"></head><body><div id="app"></div></body></html>',
        encoding="utf-8",
    )
    (project / "src" / "styles" / "main.css").write_text(
        ".reveal { opacity: 0; }\n.reveal.is-visible { opacity: 1; }\n", encoding="utf-8"
    )
    (project / "src" / "App.vue").write_text(
        "<template><router-view /></template>\n<script setup>\nimport { onMounted } from 'vue'\n"
        "onMounted(() => { document.querySelectorAll('.reveal').forEach(e => e.classList.add('is-visible')) })\n</script>\n",
        encoding="utf-8",
    )
    (project / "src" / "views" / "Home.vue").write_text(
        '<template><div class="kpis reveal">x</div></template>\n', encoding="utf-8"
    )
    state = {
        "output_targets": [],
        "written_paths": [str(project / "src" / "App.vue"), str(project / "src" / "views" / "Home.vue")],
        "user_text": "生成官网页面",
        "reference_paths": [],
        "web_audit_nudged": False,
    }
    session = {"id": "s_audit_fallback", "workspace": str(ws)}
    issues = harness_instance().runtime._web_audit_advisory(session, state)
    assert issues, "delivery audit must inspect the project written this run"
    joined = " | ".join(issues)
    assert "hidden-by-default" in joined


def test_identical_overwrite_loop_is_not_counted_as_progress(client, tmp_path, monkeypatch):
    """Rewriting identical content every step is a spin: the guard must end it."""
    workspace = tmp_path / "ws_b4"
    workspace.mkdir()
    write = _tool_call("w1", "write_file", {"path": "NOTES.md", "content": "# Notes\n\nhello\n"})
    calls = {"n": 0}

    def steps(index, messages):
        calls["n"] += 1
        if index <= 40:
            return _assistant_event([write])
        return _assistant_event([], content="完成")

    final, events = _run_fake_session(
        client, monkeypatch, workspace, "duplicate write loop", "写一份笔记", steps, timeout=25.0
    )
    assert final["status"] == "done"
    assert (workspace / "NOTES.md").is_file()
    # It stopped on the guard instead of spinning through all 40 steps.
    assert calls["n"] <= 12, calls["n"]
    summaries = [str((e.get("payload") or {}).get("summary") or "") for e in events if e["type"] == "done"]
    assert any(s.startswith("deliverable created:") for s in summaries), summaries


# --------------------------------------------------------------------------- POINT-G
def test_failed_loop_context_is_isolated_for_next_question(client, tmp_path, monkeypatch):
    """A new question after a loop-guard failure must not replay old failed calls."""
    from core.harness import harness_instance

    gateway = harness_instance().gateway
    workspace = tmp_path / "ws_ctx"
    workspace.mkdir()
    (workspace / "ref.txt").write_text("ref\n", encoding="utf-8")

    async def fake_loop(provider, model, messages, tools=None, thinking="", strict=None):
        yield _assistant_event([
            _tool_call("loopcall", "read_range", {"path": "ref.txt", "start": 1, "end": 1})
        ])

    monkeypatch.setattr(gateway, "stream", fake_loop)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "failed loop context",
            "workspace": str(workspace),
            "provider": "mock",
            "model": "mock-deterministic",
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "看看文件"})
    first = _wait_status(client, session["id"], timeout=25.0)
    assert first["status"] == "error"
    assert "no progress" in (first.get("error") or "")

    seen: list[list[dict]] = []

    async def fake_answer(provider, model, messages, tools=None, thinking="", strict=None):
        seen.append(messages)
        yield _assistant_event([], content="新问题的答案")

    monkeypatch.setattr(gateway, "stream", fake_answer)
    client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"content": "另一个电脑上的路径，找出对应开源项目地址"},
    )
    deadline = time.time() + 25.0
    second = None
    while time.time() < deadline:
        current = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
        if seen and current["status"] in ("done", "error"):
            second = current
            break
        time.sleep(0.05)
    assert seen, "the fresh run must call the model"
    assert second is not None, "second run did not finish"
    assert second["status"] == "done", second.get("error") or second
    joined = json.dumps(seen[0], ensure_ascii=False)
    assert "loopcall" not in joined, "old failed tool call must not be replayed"
    assert "另一个电脑上的路径" in joined
    assert sum(1 for item in seen[0] if item.get("role") == "user") == 1

    events, after = [], 0
    for _ in range(20):
        page = client.get(
            f"/api/sessions/{session['id']}/events", params={"after_id": after, "limit": 2000}
        ).json().get("data") or []
        if not page:
            break
        events.extend(page)
        after = page[-1]["id"]
        if len(page) < 2000:
            break
    assert any(e["type"] == "context.isolated" for e in events), "isolation must be observable"


def test_reply_task_forces_final_answer_after_repeated_loop(client, tmp_path, monkeypatch):
    """A reply task must answer with tools disabled instead of dying as an error."""
    from core.harness import harness_instance

    gateway = harness_instance().gateway
    workspace = tmp_path / "ws_force"
    workspace.mkdir()
    (workspace / "ref.txt").write_text("ref\n", encoding="utf-8")
    state = {"calls": 0, "tool_counts": []}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        state["calls"] += 1
        state["tool_counts"].append(len(tools or []))
        if tools:
            yield _assistant_event([
                _tool_call(f"rep{state['calls']}", "read_range", {"path": "ref.txt", "start": 1, "end": 1})
            ])
        else:
            yield _assistant_event([], content="最终答案：已根据已有信息作答。")

    monkeypatch.setattr(gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "force answer",
            "workspace": str(workspace),
            "provider": "mock",
            "model": "mock-deterministic",
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "看看文件"})
    final = _wait_status(client, session["id"], timeout=25.0)
    assert final["status"] == "done", final.get("error") or final
    assert not (final.get("error") or "")
    assert 0 in state["tool_counts"], "the forced-answer step must disable tools"

    events, after = [], 0
    for _ in range(20):
        page = client.get(
            f"/api/sessions/{session['id']}/events", params={"after_id": after, "limit": 2000}
        ).json().get("data") or []
        if not page:
            break
        events.extend(page)
        after = page[-1]["id"]
        if len(page) < 2000:
            break
    assert any(e["type"] == "no_progress.force_answer" for e in events)
    blob = json.dumps(events, ensure_ascii=False)
    assert "最终答案：已根据已有信息作答。" in blob
