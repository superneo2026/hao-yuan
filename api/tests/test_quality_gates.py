from __future__ import annotations

import pytest

from core import delivery
from core.links import (
    format_access_line,
    is_valid_http_url,
    normalize_http_url,
    truncate_preserving_url,
)
from core.redact import redact_text, redact_value
from harness.sandbox import SafeWorkspace, WorkspaceError
from tools import dev as dev_tools


def test_normalize_http_url_boundaries():
    assert normalize_http_url("http://127.0.0.1:20598/（运行中") == "http://127.0.0.1:20598/"
    assert normalize_http_url("http://127.0.0.1:20598/%EF%BC%88%E8%BF%90%E8%A1%8C%E4%B8%AD") == "http://127.0.0.1:20598/"
    assert normalize_http_url("https://www.workbu…") == ""
    assert normalize_http_url("https://example.com/a…") == ""
    assert normalize_http_url("(http://a/b)") == "http://a/b"
    assert normalize_http_url("echo 'http://x/（运行中'") == "http://x/"
    assert normalize_http_url("https://example.com/docs。") == "https://example.com/docs"
    assert normalize_http_url("javascript:alert(1)") == ""
    assert is_valid_http_url("http://127.0.0.1:20598/") is True
    assert is_valid_http_url("https://www.workbu…") is False
    assert is_valid_http_url("http://127.0.0.1:20598/（运行中") is False


def test_format_access_line_separates_url_from_chinese_prose():
    line = format_access_line("http://127.0.0.1:20598/（运行中", ["运行中", "HTTP 200"])
    assert "<http://127.0.0.1:20598/>" in line
    assert "（运行中 · HTTP 200）" in line
    assert "%EF%BC%88" not in line


def test_render_delivery_lines_uses_safe_autolink():
    lines = delivery.render_delivery_lines(
        {
            "access": {
                "deploy_url": "http://127.0.0.1:20598/（运行中",
                "state": "running",
                "http_status": 200,
            }
        }
    )
    joined = "\n".join(lines)
    assert "<http://127.0.0.1:20598/>" in joined
    assert "20598/（运行中" not in joined


def test_truncate_preserving_url_never_cuts_inside_url():
    url = "https://example.com/" + "a" * 120
    text = "目标：" + "说明" * 40 + url + " 收尾"
    truncated = truncate_preserving_url(text, 120)
    assert len(truncated) <= 121
    assert truncated.endswith("…")
    assert url not in truncated  # falls back before the URL instead of cutting it
    assert "https://example.com/aaa…" not in truncated
    assert all(part not in truncated for part in ("http://", url[:-1]))


def test_redacts_env_keys_provider_tokens_and_pem():
    secret = "sk-test-0123456789abcdef0123456789"
    pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----"
    payload = {
        "file": f'DEEPSEEK_API_KEY = "{secret}"\nOPENAI_API_KEY=anothersecret1234',
        "other": secret,
        "pem": pem,
        "header": "Bearer abcdefghijklmnop1234",
    }
    out = redact_value(payload)
    flattened = str(out)
    assert secret not in flattened
    assert "anothersecret1234" not in flattened
    assert "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" not in flattened
    assert "abcdefghijklmnop1234" not in flattened
    assert redact_text(f"token={secret}") != secret
    assert "-----BEGIN PRIVATE KEY-----" in out["pem"]


def test_safe_workspace_rejects_and_audits_root_escape(tmp_path):
    root = tmp_path / "workspace"
    ws = SafeWorkspace(root)
    outside = tmp_path / "deploy-info.json"
    with pytest.raises(WorkspaceError):
        ws.write_text(str(outside), "{}")
    assert not outside.exists()
    assert any(not item["allowed"] for item in ws.audit)
    ws.write_text("ok.txt", "hi")
    assert (root / "ok.txt").read_text(encoding="utf-8") == "hi"
    assert any(item["allowed"] and item["action"] == "write" for item in ws.audit)


def test_frontend_links_utility_sanitizes_urls():
    import subprocess
    from pathlib import Path

    links = Path(__file__).resolve().parents[2] / "web" / "src" / "utils" / "links.js"
    url = links.resolve().as_uri()
    script = (
        f"import {{ sanitizeHttpUrl }} from '{url}';"
        "const cases = ["
        "['http://127.0.0.1:20598/（运行中', 'http://127.0.0.1:20598/'],"
        "['http://127.0.0.1:20598/%EF%BC%88%E8%BF%90%E8%A1%8C%E4%B8%AD', 'http://127.0.0.1:20598/'],"
        "['https://www.workbu…', ''],"
        "['(http://a/b)', 'http://a/b'],"
        "['echo \\'http://x/（运行中\\'', 'http://x/']"
        "];"
        "for (const [input, expected] of cases) {"
        "  const actual = sanitizeHttpUrl(input);"
        "  if (actual !== expected) { console.error(JSON.stringify({input, expected, actual})); process.exit(1); }"
        "}"
        "console.log('links ok');"
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "links ok" in result.stdout


def test_shell_write_guard_hard_fails_outside_root(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "deploy-info.json"
    with pytest.raises(ValueError) as excinfo:
        dev_tools._guard_shell_writes(f'Set-Content -Path "{outside}" -Value x', root)
    assert "workspace policy" in str(excinfo.value)
    with pytest.raises(ValueError):
        dev_tools._guard_shell_writes(f'echo x > "{outside}"', root)
    dev_tools._guard_shell_writes("echo x > report.txt", root)
    dev_tools._guard_shell_writes("python -m pytest -q", root)
