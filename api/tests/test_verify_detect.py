from __future__ import annotations

import json

from harness.verify import detect_verify_commands, format_verify_hint


def _commands(ws) -> list[str]:
    return [item["command"] for item in detect_verify_commands(str(ws))]


def test_detects_npm_scripts(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"build": "vite build", "test": "vitest", "lint": "eslint ."}}),
        encoding="utf-8",
    )
    cmds = _commands(tmp_path)
    assert "npm run build" in cmds
    assert "npm run test" in cmds
    assert "npm run lint" in cmds


def test_prefers_pnpm_when_lockfile_present(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"build": "vite build"}}), encoding="utf-8")
    (tmp_path / "pnpm-lock.yaml").write_text("lockfileVersion: 9\n", encoding="utf-8")
    assert "pnpm run build" in _commands(tmp_path)


def test_detects_pytest_project(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_sample.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    assert "python -m pytest -q" in _commands(tmp_path)


def test_detects_pytest_from_pyproject(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = '-q'\n", encoding="utf-8")
    assert "python -m pytest -q" in _commands(tmp_path)


def test_detects_make_cargo_go(tmp_path):
    (tmp_path / "Makefile").write_text("test:\n\tpytest -q\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("[package]\nname='x'\n", encoding="utf-8")
    (tmp_path / "go.mod").write_text("module example.com/x\n", encoding="utf-8")
    cmds = _commands(tmp_path)
    assert "make test" in cmds
    assert "cargo test" in cmds
    assert "go test ./..." in cmds


def test_plain_directory_detects_nothing(tmp_path):
    (tmp_path / "README.md").write_text("hi", encoding="utf-8")
    assert detect_verify_commands(str(tmp_path)) == []
    assert format_verify_hint([]) == ""


def test_missing_workspace_is_safe():
    assert detect_verify_commands("") == []
    assert detect_verify_commands(r"Z:\definitely\missing\path") == []


def test_format_hint_lists_commands(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"build": "vite build"}}), encoding="utf-8")
    hint = format_verify_hint(detect_verify_commands(str(tmp_path)))
    assert "Auto-detected verification" in hint
    assert "npm run build" in hint


def test_system_prompt_includes_detected_verify(tmp_path):
    from types import SimpleNamespace

    from core.runtime import AgentRuntime

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    runtime = AgentRuntime.__new__(AgentRuntime)  # no harness needed for prompt assembly
    agent = SimpleNamespace(instructions="")
    prompt = runtime._system_prompt(
        {"id": "s", "workspace": str(tmp_path)},
        agent,
        "dev",
        "mock",
        "mock-model",
        "dev",
        False,
        False,
        [],
        "no skills",
        "",
    )
    assert "Auto-detected verification" in prompt
    assert "python -m pytest -q" in prompt

