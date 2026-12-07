from __future__ import annotations

from core.redact import redact_text, redact_value

# All credentials below are synthetic fixtures, never real tokens.
_FAKE_TOKEN = "0123456789abcdef0123456789abcdef"
_FAKE_PASSWORD = "example-pass-123"


def test_redacts_url_userinfo_password():
    text = f"git clone https://user:{_FAKE_PASSWORD}@example.com/org/x.git"
    out = redact_text(text)
    assert _FAKE_PASSWORD not in out
    assert "https://user:***@example.com" in out


def test_redacts_token_assignments():
    for text in (
        f"GITEE_TOKEN={_FAKE_TOKEN} python3 clone.py",
        "api_key = 'sk-abcdef0123456789abcdef'",
        "Authorization: Bearer ghp_abcdefghijklmnop1234",
    ):
        out = redact_text(text)
        assert _FAKE_TOKEN not in out
        assert "sk-abcdef0123456789abcdef" not in out
        assert "ghp_abcdefghijklmnop1234" not in out


def test_redacts_chinese_credential_label():
    out = redact_text(f"私人令牌：\n{_FAKE_TOKEN}\n帮我下载")
    assert _FAKE_TOKEN not in out


def test_does_not_mask_git_shas_or_plain_text():
    sha = "f58a8f92f094980a4679498cf4bd149784d40348"
    assert redact_text(sha) == sha
    assert redact_text("hello world, no secrets here") == "hello world, no secrets here"


def test_redact_value_is_recursive():
    payload = {
        "command": "GITEE_TOKEN=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa git clone x",
        "nested": {"list": ["password=supersecretvalue"]},
        "count": 3,
    }
    out = redact_value(payload)
    assert "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" not in out["command"]
    assert "supersecretvalue" not in out["nested"]["list"][0]
    assert out["count"] == 3
