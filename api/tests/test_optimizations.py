"""Self-tests for the optimization pass:
  ③a shell peer-escape guard, ③b web_audit required sections,
  ① orchestrator conflict governance (commit + -X theirs retry).
Run from api/: ./env1/bin/python -m pytest tests/test_optimizations.py -q
"""
from __future__ import annotations
import os
import subprocess
import tempfile
import shutil

from core.contracts import ToolContext
from tools import dev as dev_tools
from harness import orchestrator as orch


def _ctx(ws):
    return ToolContext(runtime=None, session={"id": "t"}, workspace=ws)


# ---------------- ③a shell peer-escape guard ----------------
def test_shell_guard_blocks_peer_escape(tmp_path):
    base = tmp_path
    ws = base / "haoyuan" / "TS"
    peer = base / "opencode" / "TS"
    ws.mkdir(parents=True)
    peer.mkdir(parents=True)
    (peer / "secret.txt").write_text("PEER-SECRET")
    ctx = _ctx(str(ws))
    for cmd in [
        "cp -r ../opencode ./stolen",
        "cp -r ../../opencode/TS/secret.txt .",
        f"cat {peer}/secret.txt",
        f"DST={peer}; cp -a . $DST/",
        "python3 -c \"print(open('../opencode/TS/secret.txt').read())\"",
    ]:
        try:
            dev_tools.run_shell(ctx, {"command": cmd})
            raise AssertionError(f"not blocked: {cmd}")
        except ValueError as exc:
            assert "workspace policy" in str(exc)
    # normal command inside workspace still works
    assert "ok" in dev_tools.run_shell(ctx, {"command": "echo ok"})
    # sibling guard can be disabled
    os.environ["HAOYUAN_SHELL_SIBLING_GUARD"] = "0"
    try:
        # Use a command that exists on the host shell: `cat` is POSIX-only.
        read_cmd = f'type "{peer}\\secret.txt"' if os.name == "nt" else f'cat "{peer}/secret.txt"'
        out = dev_tools.run_shell(ctx, {"command": read_cmd})
        assert "PEER-SECRET" in out
    finally:
        del os.environ["HAOYUAN_SHELL_SIBLING_GUARD"]


# ---------------- ③b web_audit required sections ----------------
def test_web_audit_required_sections(tmp_path):
    ws = tmp_path
    (ws / "index.html").write_text(
        '<!doctype html><html><head><meta name="viewport" content="width=device-width"></head>'
        '<body><header><nav><a href="#p">x</a></nav></header><main><h1>豪源</h1>'
        '<section id="p">产品能力 下载 关于 联系</section></main></body></html>', encoding="utf-8")
    (ws / "app.js").write_text("const t='产品 下载 关于 联系';", encoding="utf-8")
    ctx = _ctx(str(ws))
    req = ["产品/能力/product", "价格/定价/pricing/套餐", "下载/download", "关于/about", "联系/contact"]
    r1 = dev_tools.web_audit(ctx, {"path": ".", "required": req})
    assert "missing required content section" in r1 and "价格" in r1
    assert "missing required content section" not in dev_tools.web_audit(ctx, {"path": "."})
    (ws / "pricing.js").write_text("const p='价格 pricing 套餐 plan';", encoding="utf-8")
    r2 = dev_tools.web_audit(ctx, {"path": ".", "required": req})
    assert "missing required content section" not in r2


# ---------------- ① orchestrator merge conflict governance ----------------
def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


def _mkrepo(tmp_path):
    repo = tmp_path
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "common.txt").write_text("base\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo


def test_commit_worktree_commits_dirty_changes(tmp_path):
    repo = _mkrepo(tmp_path)
    (repo / "new.txt").write_text("hello")
    assert orch.commit_worktree(str(repo), "worker change") is True
    status = _git(repo, "status", "--porcelain").stdout.strip()
    assert status == ""


def test_merge_branch_resolves_conflict_and_keeps_work(tmp_path):
    repo = _mkrepo(tmp_path)
    # branch t1 from base edits common.txt (+ other.txt)
    _git(repo, "checkout", "-qb", f"{orch.ORCH_BRANCH_PREFIX}t1")
    (repo / "common.txt").write_text("base\nfrom-t1\n")
    (repo / "other.txt").write_text("t1-only\n")
    _git(repo, "add", "-A"); _git(repo, "commit", "-qm", "t1")
    # branch t2 from base edits the SAME file differently (+ its own file)
    _git(repo, "checkout", "-q", "master")
    _git(repo, "checkout", "-qb", f"{orch.ORCH_BRANCH_PREFIX}t2")
    (repo / "common.txt").write_text("base\nfrom-t2\n")
    (repo / "extra.txt").write_text("t2-only\n")
    _git(repo, "add", "-A"); _git(repo, "commit", "-qm", "t2")
    _git(repo, "checkout", "-q", "master")

    ok1, msg1 = orch.merge_branch(str(repo), "t1", "merge t1")
    assert ok1, msg1
    ok2, msg2 = orch.merge_branch(str(repo), "t2", "merge t2")
    assert ok2, msg2
    assert "auto-resolved" in msg2
    # both branches' non-overlapping files survive; conflict resolved (incoming wins)
    assert (repo / "other.txt").is_file()
    assert (repo / "extra.txt").is_file()
    assert "from-t2" in (repo / "common.txt").read_text()
    # repo is not left mid-merge
    assert not (repo / ".git" / "MERGE_HEAD").exists()
