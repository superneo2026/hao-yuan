from __future__ import annotations


def test_web_audit_advisory_flags_low_score(client, tmp_path):
    from core.harness import harness_instance

    workspace = tmp_path / "web"
    workspace.mkdir()
    out = workspace / "bad.html"
    out.write_text("<html><body><p>short</p></body></html>", encoding="utf-8")
    session = {"id": "s_web_audit", "workspace": str(workspace)}
    state = {
        "output_targets": [str(out)],
        "user_text": "生成一个HTML页面并保存到该目录",
        "reference_paths": [],
        "web_audit_nudged": False,
    }
    issues = harness_instance().runtime._web_audit_advisory(session, state)
    assert issues
    assert "web_audit" in issues[0]


def test_web_audit_advisory_skips_non_web_prompts(client, tmp_path):
    from core.harness import harness_instance

    workspace = tmp_path / "plain"
    workspace.mkdir()
    out = workspace / "notes.html"
    out.write_text("<html><body><p>short</p></body></html>", encoding="utf-8")
    session = {"id": "s_plain", "workspace": str(workspace)}
    state = {
        "output_targets": [str(out)],
        "user_text": "write the data to the output path",
        "reference_paths": [],
        "web_audit_nudged": False,
    }
    assert harness_instance().runtime._web_audit_advisory(session, state) == []
