from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from configs.configs import (
    DIAGNOSTICS_ENABLED,
    DIAGNOSTICS_MAX_CHARS,
    DIAGNOSTICS_TIMEOUT,
)
from harness import deliverable as deliverable_check

_PY = {".py", ".pyi"}
_JS = {".ts", ".tsx", ".js", ".jsx", ".vue", ".mjs", ".cjs"}


def _run(cmd: list[str], cwd: str, timeout: float) -> str:
    try:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return f"{Path(cmd[0]).name}: timed out after {int(timeout)}s"
    except OSError:
        return ""
    return ((result.stdout or "") + (result.stderr or "")).strip()


def collect(workspace: str, changed_files: list[str], timeout: float | None = None) -> str:
    """Return a short diagnostics report for the changed code files.

    Only cheap checks with no network dependency: Python syntax (always), ruff
    when installed, the project's local tsc/vue-tsc, and go vet. No full LSP.
    """
    if not DIAGNOSTICS_ENABLED or not changed_files:
        return ""
    budget = float(timeout or DIAGNOSTICS_TIMEOUT)
    root = Path(workspace)
    files: list[Path] = []
    for raw in changed_files:
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        try:
            path = path.resolve()
        except OSError:
            continue
        if path.is_file() and not deliverable_check.is_temp_file(path.name):
            files.append(path)
    if not files:
        return ""

    findings: list[str] = []
    py = [path for path in files if path.suffix.lower() in _PY][:10]
    for path in py:
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            compile(source, str(path), "exec")
        except SyntaxError as exc:
            findings.append(f"{path.name}:{exc.lineno or '?'}: {exc.msg}")
        except OSError:
            continue
    ruff = shutil.which("ruff")
    if py and ruff:
        report = _run([ruff, "check", "--output-format=concise", *[str(path) for path in py]], str(root), budget)
        if report:
            findings.append(report)

    js = [path for path in files if path.suffix.lower() in _JS][:10]
    if js:
        vue = any(path.suffix.lower() == ".vue" for path in js)
        bindir = root / "node_modules" / ".bin"
        names = ["vue-tsc", "tsc"] if vue else ["tsc"]
        suffix = ".cmd" if os.name == "nt" else ""
        exe = next((bindir / f"{name}{suffix}" for name in names if (bindir / f"{name}{suffix}").exists()), None)
        if exe is not None and (root / "tsconfig.json").exists():
            report = _run([str(exe), "--noEmit", "--pretty", "false"], str(root), budget)
            if report:
                findings.append(report)

    go = [path for path in files if path.suffix.lower() == ".go"]
    if go and shutil.which("go") and (root / "go.mod").exists():
        report = _run(["go", "vet", "./..."], str(root), budget)
        if report:
            findings.append(report)

    text = "\n".join(item for item in findings if item.strip())
    return text[:DIAGNOSTICS_MAX_CHARS]
