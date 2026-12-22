from __future__ import annotations

from extensions.knowledge import (
    _ensure_full_html_document,
    _fallback_html,
    _plain,
    extract_html,
    format_explicit_docs,
    is_valid_html_document,
)


def test_fallback_html_renders_markdown_as_real_page():
    content = (
        "## 财务自由\n\n"
        "- **提高主动收入**\n"
        "- 控制支出\n\n"
        "| 路径 | 风险 |\n"
        "|---|---|\n"
        "| 涨薪 | 低 |\n"
    )
    html_text = _fallback_html(content, "2027 规划")
    assert html_text.startswith("<!DOCTYPE html>")
    assert "<title>2027 规划</title>" in html_text
    assert "<h1>2027 规划</h1>" in html_text
    assert "<h2>财务自由</h2>" in html_text
    assert "<strong>提高主动收入</strong>" in html_text
    assert "<table>" in html_text and "<th>路径</th>" in html_text
    assert "<pre>" not in html_text
    assert is_valid_html_document(html_text)


def test_html_fragment_and_fence_are_normalized_to_full_document():
    fragment = "<section><h2>标题</h2><p>正文</p></section>"
    full = _ensure_full_html_document(fragment, "测试页面")
    assert full.startswith("<!DOCTYPE html>")
    assert "<main class=\"page\">" in full
    assert fragment in full
    assert is_valid_html_document(full)
    assert extract_html("说明\n```html\n" + full + "\n```\n").strip() == full.strip()


def test_knowledge_plain_strips_markdown_but_keeps_identifiers():
    assert _plain("## 标题\n\n- 第一项") == "标题 第一项"
    assert "haoyuan_engine.py" in _plain("运行 `haoyuan_engine.py` 启动")
    assert "**粗体**" not in _plain("**粗体** 正常")


def test_format_explicit_docs_includes_title_source_and_content():
    text = format_explicit_docs(
        [
            {
                "id": "d1",
                "title": "安装指南",
                "base_name": "产品资料",
                "tags": ["安装", "指南"],
                "content": "豪源支持本地部署。",
            }
        ]
    )
    assert "《安装指南》" in text
    assert "产品资料" in text
    assert "豪源支持本地部署。" in text


def _ok(response):
    body = response.json()
    assert body["code"] == 200, body
    return body["data"]


def test_knowledge_crud_search_and_files(client):
    base = _ok(
        client.post(
            "/api/knowledge/bases",
            json={"name": "测试知识库-自动化", "description": "用于回归测试", "color": "#3dd6f5"},
        )
    )
    base_id = base["id"]
    try:
        install = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={
                    "title": "产品安装指南",
                    "content": "豪源部署在用户本地，可通过 Docker 或直接运行 python 安装。",
                    "tags": "安装, 指南",
                    "pinned": True,
                },
            )
        )
        faq = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "常见问题", "content": "如何重置密码？请到设置页面操作。"},
            )
        )

        child = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "安装子页面", "content": "子页面内容", "parent_doc_id": install["id"]},
            )
        )
        assert child["parent_doc_id"] == install["id"]
        tree_after_child = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        assert any(
            d["id"] == child["id"] and d["parent_doc_id"] == install["id"] for d in tree_after_child["docs"]
        )

        listed = _ok(client.get(f"/api/knowledge/bases/{base_id}/docs"))
        assert listed["total"] == 3
        assert listed["docs"][0]["id"] == install["id"]  # pinned first
        assert listed["docs"][0]["tags"] == ["安装", "指南"]

        detail = _ok(client.get(f"/api/knowledge/docs/{install['id']}"))
        assert detail["content"].startswith("豪源部署")
        assert detail["pinned"] is True

        result = _ok(client.post("/api/knowledge/search", json={"query": "本地 安装", "base_ids": [base_id]}))
        assert result["total"] >= 1
        assert result["hits"][0]["id"] == install["id"]
        assert result["hits"][0]["base_name"] == "测试知识库-自动化"
        assert "安装" in result["hits"][0]["snippet"] or "本地" in result["hits"][0]["snippet"]

        # Restrict to a different base -> no hits.
        other = _ok(client.post("/api/knowledge/bases", json={"name": "测试知识库-空"}))
        try:
            none = _ok(client.post("/api/knowledge/search", json={"query": "本地 安装", "base_ids": [other["id"]]}))
            assert none["total"] == 0
        finally:
            client.delete(f"/api/knowledge/bases/{other['id']}")

        updated = _ok(
            client.put(
                f"/api/knowledge/docs/{install['id']}",
                json={"title": "产品安装指南 v2", "tags": "安装, 新版", "pinned": False},
            )
        )
        assert updated["title"] == "产品安装指南 v2"
        detail2 = _ok(client.get(f"/api/knowledge/docs/{install['id']}"))
        assert detail2["tags"] == ["安装", "新版"]
        assert detail2["pinned"] is False

        duplicate = _ok(client.post(f"/api/knowledge/docs/{faq['id']}/duplicate"))
        assert duplicate["id"] != faq["id"]

        renamed = _ok(client.put(f"/api/knowledge/bases/{base_id}", json={"name": "测试知识库-已改名"}))
        assert renamed["name"] == "测试知识库-已改名"

        upload = client.post(
            f"/api/knowledge/bases/{base_id}/docs",
            files={"file": ("note.md", "# 标题\n\n本地导入的内容".encode("utf-8"), "text/markdown")},
            data={"title": "导入的文档"},
        )
        uploaded = _ok(upload)
        assert uploaded["title"] == "导入的文档"

        briefs = _ok(client.get("/api/knowledge/docs/brief", params={"q": "安装"}))
        assert any(item["id"] == install["id"] for item in briefs["docs"])
        assert all("content" not in item for item in briefs["docs"])

        stats = _ok(client.get("/api/knowledge/stats"))
        assert stats["bases"] >= 1
        assert stats["docs"] >= 3

        _ok(client.delete(f"/api/knowledge/docs/{duplicate['id']}"))
        assert client.get(f"/api/knowledge/docs/{duplicate['id']}").json()["code"] == 404
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")

    remaining = _ok(client.get("/api/knowledge/bases"))["bases"]
    assert all(item["id"] != base_id for item in remaining)


def test_knowledge_reorder_bases(client):
    first = _ok(client.post("/api/knowledge/bases", json={"name": "测试-排序1"}))
    second = _ok(client.post("/api/knowledge/bases", json={"name": "测试-排序2"}))
    try:
        existing = [item["id"] for item in _ok(client.get("/api/knowledge/bases"))["bases"]]
        desired = [second["id"], first["id"], *[item for item in existing if item not in {first["id"], second["id"]}]]
        saved = _ok(client.post("/api/knowledge/bases/reorder", json={"ids": desired}))
        assert saved["ids"] == desired
        reordered = [item["id"] for item in _ok(client.get("/api/knowledge/bases"))["bases"]]
        assert reordered == desired
    finally:
        client.delete(f"/api/knowledge/bases/{first['id']}")
        client.delete(f"/api/knowledge/bases/{second['id']}")


def test_knowledge_folders_star_versions_and_related(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-进阶功能"}))
    base_id = base["id"]
    try:
        folder = _ok(client.post(f"/api/knowledge/bases/{base_id}/folders", json={"name": "子目录"}))
        folder_id = folder["id"]

        doc = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "进阶文档", "content": "# 进阶\n\n第一版内容，包含关键词 检索。", "tags": "进阶, 测试", "folder_id": folder_id},
            )
        )
        doc_id = doc["id"]

        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        assert any(f["id"] == folder_id for f in tree["folders"])
        assert any(d["id"] == doc_id and d["folder_id"] == folder_id for d in tree["docs"])

        starred = _ok(client.post(f"/api/knowledge/docs/{doc_id}/star"))
        assert starred["starred"] is True
        assert _ok(client.post(f"/api/knowledge/docs/{doc_id}/star"))["starred"] is False
        _ok(client.post(f"/api/knowledge/docs/{doc_id}/star"))

        viewed = _ok(client.post(f"/api/knowledge/docs/{doc_id}/view"))
        assert viewed["viewed_at"]
        detail = _ok(client.get(f"/api/knowledge/docs/{doc_id}"))
        assert detail["views"] >= 1
        assert detail["folder_name"] == "子目录"

        _ok(client.put(f"/api/knowledge/docs/{doc_id}", json={"content": "# 进阶\n\n第二版内容，已经更新。", "title": "进阶文档 v2"}))
        versions = _ok(client.get(f"/api/knowledge/docs/{doc_id}/versions"))["versions"]
        assert versions, "expected a snapshot after update"
        version_id = versions[0]["id"]
        preview = _ok(client.get(f"/api/knowledge/docs/{doc_id}/versions/{version_id}"))
        assert "第一版内容" in preview["content"]
        _ok(client.post(f"/api/knowledge/docs/{doc_id}/versions/{version_id}/restore"))
        restored = _ok(client.get(f"/api/knowledge/docs/{doc_id}"))
        assert "第一版内容" in restored["content"]

        _ok(client.put(f"/api/knowledge/docs/{doc_id}", json={"content": "# 进阶\n\n第三版内容。", "title": "进阶文档 v3"}))
        rolled = _ok(client.post(f"/api/knowledge/docs/{doc_id}/rollback"))
        assert rolled["id"] == doc_id
        after_rollback = _ok(client.get(f"/api/knowledge/docs/{doc_id}"))
        assert "第一版内容" in after_rollback["content"] or "第二版内容" in after_rollback["content"]
        assert after_rollback["content"] != "# 进阶\n\n第三版内容。"

        related = _ok(client.get(f"/api/knowledge/docs/{doc_id}/related"))["docs"]
        assert isinstance(related, list)

        by_star = _ok(client.get("/api/knowledge/docs", params={"starred": "true"}))
        assert any(item["id"] == doc_id for item in by_star["docs"])
        by_tag = _ok(client.get("/api/knowledge/docs", params={"tag": "进阶"}))
        assert any(item["id"] == doc_id for item in by_tag["docs"])

        stats = _ok(client.get("/api/knowledge/stats"))
        assert stats["folders"] >= 1
        assert isinstance(stats["tags"], list)

        _ok(client.put(f"/api/knowledge/folders/{folder_id}", json={"name": "改名目录"}))
        renamed_tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        assert any(f["id"] == folder_id and f["name"] == "改名目录" for f in renamed_tree["folders"])

        _ok(client.delete(f"/api/knowledge/folders/{folder_id}"))
        moved = _ok(client.get(f"/api/knowledge/docs/{doc_id}"))
        assert moved["folder_id"] == ""
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_drag_move_hierarchy(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-拖动排序"}))
    base_id = base["id"]
    try:
        folder_a = _ok(client.post(f"/api/knowledge/bases/{base_id}/folders", json={"name": "A 目录"}))
        folder_b = _ok(client.post(f"/api/knowledge/bases/{base_id}/folders", json={"name": "B 目录"}))
        folder_c = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/folders",
                json={"name": "C 子目录", "parent_id": folder_a["id"]},
            )
        )
        doc1 = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "文档一", "content": "内容一"},
            )
        )
        doc2 = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "文档二", "content": "内容二"},
            )
        )

        moved = _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": doc1["id"], "base_id": base_id, "parent_id": folder_a["id"], "position": 0},
            )
        )
        assert moved["parent_id"] == folder_a["id"]

        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": doc2["id"], "base_id": base_id, "parent_id": folder_a["id"], "position": 1},
            )
        )
        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        siblings = [d["id"] for d in sorted((d for d in tree["docs"] if d["folder_id"] == folder_a["id"]), key=lambda d: d["sort"])]
        assert siblings == [doc1["id"], doc2["id"]]

        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "folder", "id": folder_b["id"], "base_id": base_id, "parent_id": folder_a["id"], "position": 0},
            )
        )
        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        nested = next(f for f in tree["folders"] if f["id"] == folder_b["id"])
        assert nested["parent_id"] == folder_a["id"]

        cycle = client.post(
            "/api/knowledge/move",
            json={"kind": "folder", "id": folder_a["id"], "base_id": base_id, "parent_id": folder_c["id"], "position": 0},
        ).json()
        assert cycle["code"] == 400

        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "folder", "id": folder_b["id"], "base_id": base_id, "parent_id": "", "position": 0},
            )
        )
        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        root_b = next(f for f in tree["folders"] if f["id"] == folder_b["id"])
        assert root_b["parent_id"] == ""
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_nest_documents_hierarchy(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-文档层级"}))
    base_id = base["id"]
    try:
        folder = _ok(client.post(f"/api/knowledge/bases/{base_id}/folders", json={"name": "父文件夹"}))
        doc_a = _ok(client.post(f"/api/knowledge/bases/{base_id}/docs/text", json={"title": "文档A", "content": "A"}))
        doc_b = _ok(client.post(f"/api/knowledge/bases/{base_id}/docs/text", json={"title": "文档B", "content": "B"}))
        doc_c = _ok(client.post(f"/api/knowledge/bases/{base_id}/docs/text", json={"title": "文档C", "content": "C"}))

        # B 作为 A 的子文档
        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": doc_b["id"], "base_id": base_id, "parent_doc_id": doc_a["id"], "position": 0},
            )
        )
        # C 作为 B 的子文档
        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": doc_c["id"], "base_id": base_id, "parent_doc_id": doc_b["id"], "position": 0},
            )
        )
        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        by_id = {d["id"]: d for d in tree["docs"]}
        assert by_id[doc_b["id"]]["parent_doc_id"] == doc_a["id"]
        assert by_id[doc_c["id"]]["parent_doc_id"] == doc_b["id"]

        # 不能把 A 拖进其子文档 C
        cycle = client.post(
            "/api/knowledge/move",
            json={"kind": "doc", "id": doc_a["id"], "base_id": base_id, "parent_doc_id": doc_c["id"], "position": 0},
        ).json()
        assert cycle["code"] == 400

        # A 移入文件夹，子文档 B/C 一起继承 folder_id
        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": doc_a["id"], "base_id": base_id, "parent_id": folder["id"], "position": 0},
            )
        )
        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        by_id = {d["id"]: d for d in tree["docs"]}
        assert by_id[doc_a["id"]]["parent_doc_id"] == ""
        assert by_id[doc_a["id"]]["folder_id"] == folder["id"]
        assert by_id[doc_b["id"]]["folder_id"] == folder["id"]
        assert by_id[doc_c["id"]]["folder_id"] == folder["id"]

        # 删除中间文档 B，C 上移为 A 的子文档
        _ok(client.delete(f"/api/knowledge/docs/{doc_b['id']}"))
        tree = _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))
        by_id = {d["id"]: d for d in tree["docs"]}
        assert doc_b["id"] not in by_id
        assert by_id[doc_c["id"]]["parent_doc_id"] == doc_a["id"]
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_allows_empty_page_and_nested_child(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-空白页面"}))
    base_id = base["id"]
    try:
        parent = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "空白父页", "content": ""},
            )
        )
        child = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "空白子页", "content": "", "parent_doc_id": parent["id"]},
            )
        )
        assert parent["title"] == "空白父页"
        assert child["parent_doc_id"] == parent["id"]
        detail = _ok(client.get(f"/api/knowledge/docs/{child['id']}"))
        assert detail["content"] == ""
        assert detail["parent_doc_title"] == "空白父页"
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_trash_restore_and_purge(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-回收站"}))
    base_id = base["id"]
    try:
        parent = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "父页面", "content": "父内容"},
            )
        )
        child = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "子页面", "content": "子内容", "parent_doc_id": parent["id"]},
            )
        )
        child_two = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "子页面二", "content": "子内容二", "parent_doc_id": parent["id"]},
            )
        )
        grandchild = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "孙页面", "content": "孙内容", "parent_doc_id": child["id"]},
            )
        )
        all_ids = {parent["id"], child["id"], child_two["id"], grandchild["id"]}
        trashed = _ok(client.post(f"/api/knowledge/docs/{parent['id']}/trash"))
        assert set(trashed["ids"]) == all_ids
        for item_id in all_ids:
            assert client.get(f"/api/knowledge/docs/{item_id}").json()["code"] == 404
        assert _ok(client.get(f"/api/knowledge/bases/{base_id}/tree"))["docs"] == []
        listed = _ok(client.get("/api/knowledge/trash"))["docs"]
        assert {item["id"] for item in listed} == all_ids

        _ok(client.post(f"/api/knowledge/docs/{parent['id']}/restore"))
        assert _ok(client.get(f"/api/knowledge/docs/{child['id']}"))["title"] == "子页面"
        assert _ok(client.get(f"/api/knowledge/docs/{child_two['id']}"))["title"] == "子页面二"
        assert _ok(client.get(f"/api/knowledge/docs/{grandchild['id']}"))["title"] == "孙页面"
        assert _ok(client.get("/api/knowledge/trash"))["docs"] == []

        _ok(client.post(f"/api/knowledge/docs/{parent['id']}/trash"))
        purged = _ok(client.delete("/api/knowledge/trash"))
        assert purged["purged"] == 4
        for item_id in all_ids:
            assert client.get(f"/api/knowledge/docs/{item_id}").json()["code"] == 404
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_comments_sync_assets_and_settings(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-扩展能力"}))
    base_id = base["id"]
    try:
        doc = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "扩展文档", "content": "正文内容", "owner": "Neo"},
            )
        )
        doc_id = doc["id"]

        created = _ok(
            client.post(
                f"/api/knowledge/docs/{doc_id}/comments",
                json={"quote": "正文内容", "content": "这里需要补充数据来源", "author": "Neo"},
            )
        )
        assert created["resolved"] is False
        assert created["quote"] == "正文内容"
        listed = _ok(client.get(f"/api/knowledge/docs/{doc_id}/comments"))
        assert listed["total"] == 1 and listed["open"] == 1
        assert _ok(client.get(f"/api/knowledge/docs/{doc_id}"))["open_comments"] == 1

        replied = _ok(
            client.put(
                f"/api/knowledge/comments/{created['id']}",
                json={"reply": "已补充", "author": "Dola"},
            )
        )
        assert replied["replies"][0]["content"] == "已补充"
        resolved = _ok(client.put(f"/api/knowledge/comments/{created['id']}", json={"resolved": True}))
        assert resolved["resolved"] is True and resolved["resolved_at"]
        assert _ok(client.get(f"/api/knowledge/docs/{doc_id}/comments"))["open"] == 0
        _ok(client.delete(f"/api/knowledge/comments/{created['id']}"))
        assert _ok(client.get(f"/api/knowledge/docs/{doc_id}/comments"))["total"] == 0

        _ok(client.put("/api/knowledge/sync/syn_0123456789ab", json={"content": "同步内容"}))
        sync = _ok(client.get("/api/knowledge/sync/syn_0123456789ab"))
        assert sync["content"] == "同步内容"
        assert _ok(client.get("/api/knowledge/sync/syn_fedcba987654"))["missing"] is True
        assert client.get("/api/knowledge/sync/not-a-sync-id").json()["code"] == 404

        upload = client.post(
            "/api/knowledge/assets",
            files={"file": ("pixel.png", b"\x89PNG\r\n\x1a\n", "image/png")},
        )
        asset = _ok(upload)
        assert asset["url"] == f"/api/knowledge/assets/{asset['id']}"
        fetched = client.get(asset["url"])
        assert fetched.status_code == 200
        assert fetched.content == b"\x89PNG\r\n\x1a\n"

        updated = _ok(
            client.put(
                f"/api/knowledge/docs/{doc_id}",
                json={
                    "settings": {"width": "wide", "fontSize": "lg"},
                    "is_template": True,
                    "editor": "Dola",
                },
            )
        )
        assert updated["is_template"] is True
        assert updated["settings"]["width"] == "wide"
        detail = _ok(client.get(f"/api/knowledge/docs/{doc_id}"))
        assert detail["settings"]["fontSize"] == "lg"
        assert detail["is_template"] is True
        assert detail["last_editor"] == "Dola"
        templates = _ok(client.get("/api/knowledge/templates"))["templates"]
        assert any(item["id"] == doc_id for item in templates)

        named = _ok(
            client.post(f"/api/knowledge/docs/{doc_id}/versions", json={"label": "里程碑", "author": "Neo"})
        )
        versions = _ok(client.get(f"/api/knowledge/docs/{doc_id}/versions"))["versions"]
        assert versions[0]["id"] == named["id"]
        assert versions[0]["label"] == "里程碑"
        assert versions[0]["author"] == "Neo"
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_ai_endpoint_uses_mock_provider(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-AI"}))
    base_id = base["id"]
    try:
        doc = _ok(
            client.post(
                f"/api/knowledge/bases/{base_id}/docs/text",
                json={"title": "AI 文档", "content": "豪源知识库支持在线文档与检索。"},
            )
        )
        answer = _ok(
            client.post(
                "/api/knowledge/ai",
                json={"doc_id": doc["id"], "action": "summarize"},
            )
        )
        assert answer["action"] == "summarize"
        assert answer["mock"] is True
        assert isinstance(answer["text"], str) and answer["text"]

        streamed = client.post(
            "/api/knowledge/ai/stream",
            json={"doc_id": doc["id"], "action": "summarize"},
        )
        assert streamed.status_code == 200
        assert "text/event-stream" in streamed.headers.get("content-type", "")
        assert "event: meta" in streamed.text
        assert "event: delta" in streamed.text
        assert "event: done" in streamed.text

        missing = client.post(
            "/api/knowledge/ai", json={"doc_id": doc["id"], "action": "polish"}
        ).json()
        assert missing["code"] == 400
        unsupported = client.post("/api/knowledge/ai", json={"action": "unknown"}).json()
        assert unsupported["code"] == 400
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")


def test_knowledge_plain_strips_block_containers():
    text = "::: callout 💡\n重点内容\n:::\n\n::: bitable\n[{\"a\":1}]\n:::\n\n<span style=\"color:#f00\">彩色</span>"
    plain = _plain(text)
    assert "重点内容" in plain
    assert "彩色" in plain
    assert ":::" not in plain
    assert "bitable" not in plain
    assert "<span" not in plain


import json

from extensions.knowledge import to_ai_markdown, _diagram_counts


def _sample_flow():
    return json.dumps(
        {
            "version": 1,
            "nodes": [
                {"id": "n1", "type": "start", "text": "开启部署"},
                {"id": "n2", "type": "decision", "text": "测试是否通过？"},
                {"id": "n3", "type": "end", "text": "发布上线"},
            ],
            "edges": [
                {"id": "e1", "sourceNodeId": "n1", "targetNodeId": "n2", "text": ""},
                {"id": "e2", "sourceNodeId": "n2", "targetNodeId": "n3", "text": "通过"},
            ],
        },
        ensure_ascii=False,
    )


def _sample_mindmap():
    return json.dumps(
        {
            "version": 1,
            "direction": "right",
            "root": {
                "id": "r",
                "text": "豪源项目",
                "children": [
                    {"id": "c1", "text": "后端", "note": "FastAPI", "children": [{"id": "c11", "text": "知识库"}]},
                    {"id": "c2", "text": "前端", "children": [{"id": "c21", "text": "思维导图"}]},
                ],
            },
        },
        ensure_ascii=False,
    )


def test_flow_and_mindmap_convert_to_ai_readable_structure():
    content = (
        "# 部署手册\n\n正文说明\n\n"
        f"::: flow\n{_sample_flow()}\n:::\n\n"
        f"::: mindmap\n{_sample_mindmap()}\n:::\n"
    )
    markdown = to_ai_markdown(content)
    assert "【流程图】" in markdown
    assert "开启部署（类型：开始" in markdown
    assert "测试是否通过？（类型：判断" in markdown
    assert "开启部署 --> 测试是否通过？" in markdown
    assert "测试是否通过？ --[通过]--> 发布上线" in markdown
    assert '"nodes"' not in markdown and '"sourceNodeId"' not in markdown
    assert "【思维导图】" in markdown
    assert "- 豪源项目" in markdown
    assert "  - 后端（备注：FastAPI）" in markdown
    assert "    - 知识库" in markdown
    assert "    - 思维导图" in markdown
    assert _diagram_counts(content) == {"flow": 1, "mindmap": 1}

    plain = _plain(content)
    assert "开启部署" in plain and "发布上线" in plain
    assert "通过" in plain
    assert "豪源项目" in plain and "知识库" in plain
    assert ":::" not in plain and '"nodes"' not in plain


def test_format_explicit_docs_marks_structured_diagrams():
    text = format_explicit_docs(
        [
            {
                "id": "d1",
                "title": "流程与导图",
                "base_name": "产品资料",
                "tags": [],
                "content": to_ai_markdown(f"::: flow\n{_sample_flow()}\n:::\n\n::: mindmap\n{_sample_mindmap()}\n:::"),
                "diagrams": {"flow": 1, "mindmap": 1},
            }
        ]
    )
    assert "已转换为 AI 可读的结构化文本" in text
    assert "含流程图 1 个、思维导图 1 个（已结构化）" in text
    assert "开启部署 --> 测试是否通过？" in text
    assert "  - 后端（备注：FastAPI）" in text


def test_knowledge_standalone_docs_and_cross_base_move(client):
    base_a = _ok(client.post("/api/knowledge/bases", json={"name": "测试-跨库A"}))
    base_b = _ok(client.post("/api/knowledge/bases", json={"name": "测试-跨库B"}))
    cleanup_ids: list[str] = []
    try:
        standalone = _ok(
            client.post(
                "/api/knowledge/docs/text",
                json={"base_id": "", "title": "独立文档", "content": "不属于任何知识库的内容"},
            )
        )
        cleanup_ids.append(standalone["id"])
        assert standalone["base_id"] == ""
        tree = _ok(client.get("/api/knowledge/standalone/tree"))
        assert any(d["id"] == standalone["id"] for d in tree["docs"])
        detail = _ok(client.get(f"/api/knowledge/docs/{standalone['id']}"))
        assert detail["base_id"] == ""
        assert detail["base_name"] == ""
        listed = _ok(client.get("/api/knowledge/docs"))
        assert any(d["id"] == standalone["id"] and d["base_id"] == "" for d in listed["docs"])
        bases_info = _ok(client.get("/api/knowledge/bases"))
        assert bases_info["standalone"]["doc_count"] >= 1

        child = _ok(
            client.post(
                "/api/knowledge/docs/text",
                json={"base_id": "", "title": "独立子页", "content": "子页", "parent_doc_id": standalone["id"]},
            )
        )
        cleanup_ids.append(child["id"])
        assert child["parent_doc_id"] == standalone["id"]

        folder_b = _ok(client.post(f"/api/knowledge/bases/{base_b['id']}/folders", json={"name": "B 目录"}))
        moved = _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": standalone["id"], "base_id": base_b["id"], "parent_id": folder_b["id"]},
            )
        )
        assert moved["base_id"] == base_b["id"]
        assert moved["previous_base_id"] == ""
        tree_b = _ok(client.get(f"/api/knowledge/bases/{base_b['id']}/tree"))
        by_id = {d["id"]: d for d in tree_b["docs"]}
        assert by_id[standalone["id"]]["folder_id"] == folder_b["id"]
        assert by_id[child["id"]]["base_id"] == base_b["id"]
        assert all(d["id"] not in {standalone["id"], child["id"]} for d in _ok(client.get("/api/knowledge/standalone/tree"))["docs"])

        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": standalone["id"], "base_id": base_a["id"], "parent_id": ""},
            )
        )
        tree_a = _ok(client.get(f"/api/knowledge/bases/{base_a['id']}/tree"))
        assert any(d["id"] == standalone["id"] and d["folder_id"] == "" for d in tree_a["docs"])

        _ok(
            client.post(
                "/api/knowledge/move",
                json={"kind": "doc", "id": standalone["id"], "base_id": "", "parent_id": ""},
            )
        )
        assert any(d["id"] == standalone["id"] for d in _ok(client.get("/api/knowledge/standalone/tree"))["docs"])
        assert _ok(client.get(f"/api/knowledge/docs/{child['id']}"))["base_id"] == ""
    finally:
        client.delete(f"/api/knowledge/bases/{base_a['id']}")
        client.delete(f"/api/knowledge/bases/{base_b['id']}")
        for doc_id in cleanup_ids:
            client.delete(f"/api/knowledge/docs/{doc_id}")


def test_knowledge_search_and_slices_read_diagrams(client):
    base = _ok(client.post("/api/knowledge/bases", json={"name": "测试-图表结构化"}))
    base_id = base["id"]
    try:
        content = f"::: flow\n{_sample_flow()}\n:::\n\n::: mindmap\n{_sample_mindmap()}\n:::"
        _ok(client.post(f"/api/knowledge/bases/{base_id}/docs/text", json={"title": "部署图谱", "content": content}))
        result = _ok(client.post("/api/knowledge/search", json={"query": "测试是否通过", "base_ids": [base_id]}))
        assert result["total"] >= 1
        hit = result["hits"][0]
        assert "测试是否通过" in hit["snippet"]
        assert ":::" not in hit["snippet"]
        result2 = _ok(client.post("/api/knowledge/search", json={"query": "思维导图", "base_ids": [base_id]}))
        assert result2["total"] >= 1
        assert "【思维导图】" in result2["hits"][0]["snippet"] or "思维导图" in result2["hits"][0]["snippet"]
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")
