"""Repository hygiene checks for the open-source engine repo.

Guards against committing runtime secrets/data and against accidental
re-introduction of kernel -> plugin/extension layering violations.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
API_DIR = REPO_ROOT / "api"

SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
)

FORBIDDEN_TRACKED_NAMES = (
    "secrets_local.py",
    ".db_secret",
    ".env",
    "cli-secret",
)
FORBIDDEN_TRACKED_SUFFIXES = (".db", ".log", ".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3")


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _require_git() -> None:
    if not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout (packaged install)")
    probe = _git("rev-parse", "--is-inside-work-tree")
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        pytest.skip("git is unavailable")


def test_sensitive_runtime_paths_are_ignored():
    _require_git()
    paths = [
        "api/configs/secrets_local.py",
        "api/configs/.db_secret",
        "api/data/haoyuan.db",
        "api/data/cli-secret",
        "api/data-8031/haoyuan.db",
        "api/server.log",
        "api/community.db",
        ".env",
    ]
    for path in paths:
        result = _git("check-ignore", "-q", "--no-index", path)
        assert result.returncode == 0, f"{path} must be gitignored so secrets/runtime data never enter git"


def test_no_sensitive_or_runtime_files_tracked():
    _require_git()
    listed = _git("ls-files")
    assert listed.returncode == 0, listed.stderr
    offenders: list[str] = []
    for rel in listed.stdout.splitlines():
        name = Path(rel).name
        if name in FORBIDDEN_TRACKED_NAMES:
            offenders.append(rel)
            continue
        if name.startswith(".env.") and name != ".env.example":
            offenders.append(rel)
            continue
        if name.lower().endswith(FORBIDDEN_TRACKED_SUFFIXES):
            offenders.append(rel)
        if name.endswith("id_rsa") or name.endswith("id_ed25519"):
            offenders.append(rel)
    assert not offenders, "sensitive/runtime files are tracked in git: " + ", ".join(offenders)


def test_no_high_confidence_secrets_in_tracked_source():
    _require_git()
    listed = _git("ls-files")
    assert listed.returncode == 0, listed.stderr
    hits: list[str] = []
    for rel in listed.stdout.splitlines():
        normalized = rel.replace("\\", "/")
        if any(part in normalized.split("/") for part in ("tests", "test")):
            continue
        path = REPO_ROOT / rel
        if rel.endswith(("package-lock.json", ".svg", ".png", ".jpg", ".ico", ".woff", ".woff2")):
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:4096]:
            continue
        text = data.decode("utf-8", "ignore")
        for pattern in SECRET_PATTERNS:
            match = pattern.search(text)
            if match:
                line_no = text.count("\n", 0, match.start()) + 1
                hits.append(f"{rel}:{line_no}")
                break
    assert not hits, "high-confidence secret patterns found in tracked files: " + ", ".join(hits)


def _module_roots(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    roots: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.append(node.module)
    return roots


def test_kernel_never_imports_plugins():
    offenders: list[str] = []
    for path in sorted((API_DIR / "core").glob("*.py")):
        for module in _module_roots(path):
            if module == "plugins" or module.startswith("plugins."):
                offenders.append(f"{path.name} -> {module}")
    assert not offenders, "core/ kernel must not import plugins/: " + ", ".join(offenders)


def test_connector_market_uses_core_safety_helpers():
    path = API_DIR / "core" / "connector_market.py"
    modules = _module_roots(path)
    assert not any(m == "extensions" or m.startswith("extensions.") for m in modules), (
        "core/connector_market.py must not import extensions.* (helpers live in core/market_safety.py)"
    )
    assert "core.market_safety" in modules
