from __future__ import annotations

from core.contracts import ToolCall, ToolContext
from tools import dev


def _ctx(tmp_path):
    return ToolContext(
        runtime=None,
        session={"id": "s-edit"},
        workspace=str(tmp_path),
        call=ToolCall(call_id="c1", name="apply_patch", arguments={}),
    )


def test_apply_patch_preserves_crlf(tmp_path):
    target = tmp_path / "demo.txt"
    target.write_bytes(b"line one\r\nline two\r\nline three\r\n")
    patch = "@@ -1,3 +1,3 @@\n line one\n-line two\n+line TWO\n line three\n"
    dev.apply_patch(_ctx(tmp_path), {"path": "demo.txt", "patch": patch})
    assert target.read_bytes() == b"line one\r\nline TWO\r\nline three\r\n"


def test_search_replace_blocks_tolerate_eol(tmp_path):
    target = tmp_path / "demo.txt"
    target.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")
    patch = "<<<<<<< SEARCH\nalpha\nbeta\n=======\nalpha\nBETA\n>>>>>>> REPLACE"
    dev.apply_patch(_ctx(tmp_path), {"path": "demo.txt", "patch": patch})
    assert target.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"


def test_multi_edit_preserves_crlf(tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_bytes(b"one\r\ntwo\r\n")
    b.write_bytes(b"three\r\nfour\r\n")
    dev.multi_edit(
        _ctx(tmp_path),
        {
            "edits": [
                {"path": "a.txt", "old": "two", "new": "TWO"},
                {"path": "b.txt", "old": "four", "new": "FOUR"},
            ]
        },
    )
    assert a.read_bytes() == b"one\r\nTWO\r\n"
    assert b.read_bytes() == b"three\r\nFOUR\r\n"
