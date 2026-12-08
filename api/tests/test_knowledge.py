from __future__ import annotations

from extensions.knowledge import _plain


def test_knowledge_plain_strips_markdown_but_keeps_identifiers():
    assert _plain("## 标题\n\n- 第一项") == "标题 第一项"
    assert "haoyuan_engine.py" in _plain("运行 `haoyuan_engine.py` 启动")
    assert "**粗体**" not in _plain("**粗体** 正常")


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

        listed = _ok(client.get(f"/api/knowledge/bases/{base_id}/docs"))
        assert listed["total"] == 2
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

        stats = _ok(client.get("/api/knowledge/stats"))
        assert stats["bases"] >= 1
        assert stats["docs"] >= 3

        _ok(client.delete(f"/api/knowledge/docs/{duplicate['id']}"))
        assert client.get(f"/api/knowledge/docs/{duplicate['id']}").json()["code"] == 404
    finally:
        client.delete(f"/api/knowledge/bases/{base_id}")

    remaining = _ok(client.get("/api/knowledge/bases"))["bases"]
    assert all(item["id"] != base_id for item in remaining)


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
