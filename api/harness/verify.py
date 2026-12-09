from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# Reading a whole package.json is cheap; cap it so a giant lockfile-like file
# cannot stall the prompt build.
_MAX_READ_BYTES = 200_000
_MAX_HINT_COMMANDS = 4

_PY_PROJECT_FILES = (
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
    "conftest.py",
)
_MAKE_TEST_RE = re.compile(r"(?m)^\s*test\s*:")
_SHELL_TEST_RE = re.compile(r"(?m)^\s*(?:\S*/)?(?:run-tests|run_tests|check)(?:\.sh|\.py)?\s*$")


def _read_text(path: Path, limit: int = _MAX_READ_BYTES) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return handle.read(limit)
    except OSError:
        return ""


def _package_manager(ws: Path) -> str:
    if (ws / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (ws / "yarn.lock").is_file():
        return "yarn"
    if (ws / "bun.lockb").is_file() or (ws / "bun.lock").is_file():
        return "bun"
    return "npm"


def _has_pytest(ws: Path) -> bool:
    for name in ("pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml"):
        path = ws / name
        if not path.is_file():
            continue
        body = _read_text(path).lower()
        if "[pytest]" in body or "[tool:pytest]" in body or "pytest" in body:
            return True
    if (ws / "conftest.py").is_file():
        return True
    if (ws / "tests").is_dir():
        return True
    try:
        return any(ws.glob("test_*.py"))
    except OSError:
        return False


def detect_verify_commands(workspace: str, limit: int = _MAX_HINT_COMMANDS) -> list[dict[str, Any]]:
    """Return the project's likely verification commands (test/lint/build/typecheck).

    This is advisory: it looks at common project manifests and returns the
    command an engineer would run, so the agent does not have to guess. Each
    entry is ``{"name", "command", "source"}``.
    """
    if not workspace:
        return []
    ws = Path(workspace)
    if not ws.is_dir():
        return []

    found: list[dict[str, Any]] = []

    def add(name: str, command: str, source: str) -> None:
        if any(item["command"] == command for item in found):
            return
        found.append({"name": name, "command": command, "source": source})

    # Node / JS / TS: prefer the scripts the project actually declares.
    package_json = ws / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(_read_text(package_json) or "{}")
        except (ValueError, TypeError):
            data = {}
        scripts = data.get("scripts") if isinstance(data, dict) else None
        if isinstance(scripts, dict):
            pm = _package_manager(ws)
            for key in ("test", "typecheck", "lint", "build"):
                if key in scripts:
                    add(f"{key} (package.json)", f"{pm} run {key}", "package.json")

    # Python: only when the project is actually pytest-shaped.
    if _has_pytest(ws):
        add("pytest", "python -m pytest -q", "python project")

    # Makefile with a `test` target.
    makefile = ws / "Makefile"
    if makefile.is_file() and _MAKE_TEST_RE.search(_read_text(makefile)):
        add("make test", "make test", "Makefile")

    # Compiled ecosystems.
    if (ws / "Cargo.toml").is_file():
        add("cargo test", "cargo test", "Cargo.toml")
    if (ws / "go.mod").is_file():
        add("go test", "go test ./...", "go.mod")

    # A repo-local test runner script.
    for candidate in ("run-tests.sh", "run_tests.sh", "check.sh"):
        if (ws / candidate).is_file():
            add(candidate, f"bash {candidate}", candidate)
            break

    return found[: max(1, int(limit))]


def format_verify_hint(commands: list[dict[str, Any]]) -> str:
    """Render a compact system-prompt block, or '' when nothing was detected."""
    if not commands:
        return ""
    lines = [
        "\n# Auto-detected verification (read from project files at task start)",
        "Run the matching command after code edits instead of guessing; fix failures before finishing:",
    ]
    for item in commands:
        lines.append(f"- {item['name']}: `{item['command']}`")
    lines.append(
        "If one fails only because the toolchain is not installed, fall back to the project's documented command."
    )
    return "\n".join(lines) + "\n"
