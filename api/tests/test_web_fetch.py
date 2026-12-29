from __future__ import annotations

import asyncio

from harness import webfetch


def test_html_to_text_strips_markup_and_scripts():
    html = (
        "<html><head><title>T</title><style>.a{color:red}</style></head>"
        "<body><script>var x = 1;</script><h1>标题</h1><p>Hello <b>world</b></p></body></html>"
    )
    text = webfetch.html_to_text(html)
    assert "标题" in text
    assert "Hello" in text and "world" in text
    assert "var x" not in text
    assert "color:red" not in text


def test_clip_keeps_head_and_tail():
    text = "a" * 1000 + "MIDDLE" + "b" * 1000
    clipped, was_clipped = webfetch._clip(text, 400)
    assert was_clipped
    assert len(clipped) < len(text)
    assert clipped.startswith("a")
    assert clipped.rstrip().endswith("b")


def test_validate_url_blocks_private_and_bad_schemes():
    for url in (
        "file:///etc/passwd",
        "ftp://example.com/x",
        "http://127.0.0.1:8030/",
        "http://localhost/",
        "http://[::1]/",
    ):
        try:
            webfetch._validate_url(url)
        except ValueError:
            continue
        raise AssertionError(f"expected {url} to be rejected")


def test_fetch_returns_error_text_for_blocked_host():
    result = asyncio.run(webfetch.fetch("http://127.0.0.1:8030/"))
    assert result.startswith("[web_fetch] error:")


def test_format_json_payload_compacts_github_search():
    payload = {
        "total_count": 2,
        "items": [
            {
                "full_name": "owner/repo",
                "html_url": "https://github.com/owner/repo",
                "stargazers_count": 123,
                "language": "Python",
                "description": "A useful agent harness",
                "avatar_url": "https://avatars.githubusercontent.com/u/1",
                "owner": {"login": "owner", "id": 1},
            },
            {
                "full_name": "other/project",
                "html_url": "https://github.com/other/project",
                "stargazers_count": 7,
                "language": "TypeScript",
                "description": "Another project",
            },
        ],
    }
    out = webfetch.format_json_payload(payload)
    assert "total_count: 2" in out
    assert "owner/repo" in out and "https://github.com/owner/repo" in out
    assert "stars=123" in out and "lang=Python" in out
    assert "avatar_url" not in out
    assert len(out) < 500


def test_format_json_payload_reports_rate_limit_message():
    out = webfetch.format_json_payload(
        {"message": "API rate limit exceeded for 1.2.3.4", "documentation_url": "https://docs.github.com"}
    )
    assert out.startswith("rate limit message:")
    assert "rate limit" in out.lower()
