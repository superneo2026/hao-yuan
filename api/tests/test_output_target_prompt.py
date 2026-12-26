from __future__ import annotations

from core.prompts import output_target_prompt
from core.task_contract import build_contract


def test_kb_output_target_prompt_explains_destination_without_truncation():
    prompt = output_target_prompt("kb")
    assert "knowledge base document" in prompt
    assert "输出方案到" in prompt
    assert "NOT a truncated message" in prompt
    assert "NEVER ask the user to supply" in prompt
    assert "Preserve the user's real semantic intent" in prompt
    assert "Do NOT create, write, edit, or move any files" in prompt


def test_html_output_target_prompt_requires_html_first_reply():
    prompt = output_target_prompt("html")
    assert "standalone HTML page" in prompt
    assert "FIRST reply" in prompt
    assert "```html" in prompt
    assert "输出方案到" in prompt
    assert "Do NOT create, write, edit, or move" in prompt


def test_unknown_output_mode_has_no_prompt():
    assert output_target_prompt("") == ""
    assert output_target_prompt("file") == ""


def test_output_target_contract_keeps_user_text_and_destination_separate():
    text = "输出方案到"
    kb = build_contract(text, workspace=r"D:\Env", output_target={"mode": "kb"})
    assert kb.intent == "artifact_build"
    assert kb.deliverable == "reply_kb"
    assert kb.write_required is False
    assert kb.allow_write is False
    assert kb.allow_shell is False
    html = build_contract(text, workspace=r"D:\Env", output_target={"mode": "html"})
    assert html.deliverable == "reply_html"
    assert html.write_required is False
    assert html.allow_write is False
    # The typed message is only metadata-adjacent; it is never rewritten.
    assert text == "输出方案到"
