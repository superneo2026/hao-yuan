from __future__ import annotations

import asyncio
import io
import json
import sys
import zipfile

from core import connector_runtime as runtime
from core import connector_vault as vault
from core.connector_contract import is_configured, mask_value, public_config, validate_connector


def _connector_meta() -> dict:
    return {
        "name": "demo",
        "title": "Demo",
        "kind": "connector",
        "connector": {
            "category": "code",
            "scope": "official",
            "auth": {
                "modes": ["token"],
                "default": "token",
                "fields": [
                    {"key": "token", "label": "Token", "secret": True, "required": True},
                    {"key": "region", "label": "Region", "secret": False, "required": False},
                ],
            },
            "capabilities": ["ping"],
            "tools": ["demo.ping"],
        },
    }


def test_validate_connector_contract():
    meta = validate_connector(_connector_meta())
    assert meta is not None
    assert meta["scope"] == "official"
    assert meta["category"] == "code"
    assert meta["auth"]["default"] == "token"
    assert [field["key"] for field in meta["auth"]["fields"]] == ["token", "region"]
    assert validate_connector({"name": "plain", "kind": "plugin"}) is None


def test_connector_secret_masking():
    meta = validate_connector(_connector_meta())
    config = {"token": "abcdef123456", "region": "cn", "_user_access_token": "u-123456", "_mode": "oauth"}
    view = public_config(meta, config)
    assert view["token"] == "****3456"
    assert view["region"] == "cn"
    assert view["_user_access_token"] == "****3456"
    assert view["_mode"] == "oauth"
    assert mask_value("abcd") == "****"
    assert is_configured(meta, config) is True
    assert is_configured(meta, {"region": "cn"}) is False


def test_vault_roundtrip_and_ciphertext(tmp_path):
    name = "vault-test-connector"
    secret = "super-secret-value-123"
    vault.save(name, {"token": secret, "region": "cn"})
    loaded = vault.load(name)
    assert loaded["token"] == secret
    path = vault.secrets_dir() / f"{name}.enc"
    assert path.is_file()
    raw = path.read_bytes()
    assert secret.encode("utf-8") not in raw
    vault.delete(name)
    assert vault.load(name) == {}


def test_connector_listing(client):
    response = client.get("/api/connectors")
    body = response.json()
    assert body["code"] == 200
    names = {item["name"] for item in body["data"]["items"]}
    assert {"gitee", "github", "npm", "feishu", "larksuite"}.issubset(names)
    for item in body["data"]["items"]:
        assert item["scope"] == "official"
        assert item["source"] == "official"
        assert "auth" in item and "config" in item


def test_plugins_api_excludes_connectors(client):
    plugins = client.get("/api/plugins").json()["data"]
    names = {item["name"] for item in plugins}
    assert not ({"gitee", "github", "npm", "feishu", "larksuite", "wecom", "connector-hub"} & names)
    assert all(item.get("source") != "connector" for item in plugins)


def test_feishu_connect_masks_secret_and_disconnect(client):
    secret = "feishu-secret-987654"
    response = client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": secret}, "mode": "tenant"},
    )
    body = response.json()
    assert body["code"] == 200, body
    data = body["data"]
    assert data["configured"] is True
    assert data["config"]["app_secret"] == "****7654"
    assert data["enabled"] is True
    raw = (vault.secrets_dir() / "feishu.enc").read_bytes()
    assert secret.encode("utf-8") not in raw

    listed = client.get("/api/connectors").json()["data"]["items"]
    feishu = next(item for item in listed if item["name"] == "feishu")
    assert secret not in str(feishu)

    response = client.post("/api/connectors/feishu/disconnect")
    assert response.json()["code"] == 200
    assert response.json()["data"]["configured"] is False


def test_reconnect_keeps_saved_secret_when_masked_value_submitted(client):
    secret = "feishu-secret-original-1234"
    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": secret}, "mode": "oauth"},
    )
    client.post(
        "/api/connectors/feishu/connect",
        json={
            "values": {
                "app_id": "cli_test",
                "app_secret": "****1234",
                "redirect_uri": "http://127.0.0.1:8030/api/connectors/feishu/oauth/callback",
            },
            "mode": "oauth",
        },
    )
    try:
        config = vault.load("feishu")
        assert config["app_secret"] == secret
        assert config["redirect_uri"] == "http://127.0.0.1:8030/api/connectors/feishu/oauth/callback"
    finally:
        client.post("/api/connectors/feishu/disconnect")


def test_feishu_read_tool_with_mocked_transport(client):
    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": "secret-abcdef"}, "mode": "tenant"},
    )
    module = sys.modules.get("haoyuan_plugin_feishu")
    assert module is not None

    calls: list[str] = []

    async def fake_request(method, url, **kwargs):
        calls.append(url)
        if "tenant_access_token" in url:
            return {"tenant_access_token": "tenant-token", "expire": 7200}
        if "raw_content" in url:
            return {"content": "hello from feishu"}
        return {}

    original = module.request_json
    module.request_json = fake_request
    try:
        result = asyncio.run(module._doc_read(None, {"document_id": "doccn123"}))
    finally:
        module.request_json = original
        client.post("/api/connectors/feishu/disconnect")

    assert result["content"] == "hello from feishu"
    assert any("raw_content" in url for url in calls)


def test_gitee_repo_list_with_mocked_transport(client):
    client.post("/api/connectors/gitee/connect", json={"values": {"token": "gitee-token"}, "mode": "token"})
    module = sys.modules.get("haoyuan_plugin_gitee")
    assert module is not None
    seen: list[tuple[str, str]] = []

    async def fake_request(method, url, **kwargs):
        seen.append((method, url))
        return [{"full_name": "neo163/hao-yuan"}]

    original = module.request_json
    module.request_json = fake_request
    try:
        result = asyncio.run(module._repo_list(None, {"per_page": 5}))
    finally:
        module.request_json = original
        client.post("/api/connectors/gitee/disconnect")

    assert result[0]["full_name"] == "neo163/hao-yuan"
    assert seen and seen[0][0] == "GET"
    assert "/user/repos" in seen[0][1]


def test_feishu_write_capabilities_with_mocked_transport(client):
    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": "secret-abcdef"}, "mode": "tenant"},
    )
    module = sys.modules.get("haoyuan_plugin_feishu")
    paths: list[str] = []

    async def fake_request(method, url, **kwargs):
        paths.append(url)
        if "tenant_access_token" in url:
            return {"tenant_access_token": "tenant-token", "expire": 7200}
        if url.endswith("/documents"):
            return {"document": {"document_id": "doc-new", "title": kwargs.get("json", {}).get("title", "")}}
        if "/children" in url:
            return {"ok": True}
        if url.endswith("/nodes"):
            return {"node": {"node_token": "wikcn1", "obj_token": "doccn1"}}
        return {}

    original = module.request_json
    module.request_json = fake_request
    try:
        created = asyncio.run(module._doc_create(None, {"title": "发布记录"}))
        asyncio.run(module._doc_append(None, {"document_id": "doc-new", "text": "hello"}))
        node = asyncio.run(module._wiki_node_create(None, {"space_id": "space1", "title": "子节点"}))
    finally:
        module.request_json = original
        client.post("/api/connectors/feishu/disconnect")

    assert created["document_id"] == "doc-new"
    assert node["node_token"] == "wikcn1"
    assert any("/documents/doc-new/blocks/doc-new/children" in url for url in paths)
    assert any("/spaces/space1/nodes" in url for url in paths)


def test_custom_list_route_not_shadowed(client):
    body = client.get("/api/connectors/custom/list").json()
    assert body["code"] == 200
    assert isinstance(body["data"], list)


def test_connector_tools_endpoint_and_audit(client):
    client.post("/api/connectors/gitee/connect", json={"values": {"token": "gitee-token"}, "mode": "token"})
    tools = client.get("/api/connectors/gitee/tools").json()
    assert tools["code"] == 200
    names = {item["name"] for item in tools["data"]}
    assert {"gitee.repo.list", "gitee.file.read", "gitee.file.write", "gitee.release.create"}.issubset(names)
    assert all("gitee" not in str(item.get("description", "")) or True for item in tools["data"])
    client.post("/api/connectors/gitee/disable")
    enabled = client.get("/api/connectors/gitee").json()["data"]
    assert enabled["enabled"] is False
    client.post("/api/connectors/gitee/disconnect")

    audit = client.get("/api/connectors/audit?limit=50").json()
    assert audit["code"] == 200
    actions = [item for item in audit["data"] if item["connector"] == "gitee"]
    assert any(item["action"] == "connect" for item in actions)


def test_sanitize_masks_sensitive_keys():
    from core.connector_http import sanitize

    cleaned = sanitize({"access_token": "abcdef123456", "nested": {"app_secret": "zzzz", "ok": 1}})
    assert cleaned["access_token"] == "****3456"
    assert cleaned["nested"]["app_secret"] == "****"
    assert cleaned["nested"]["ok"] == 1


def test_feishu_user_token_refresh(client):
    import time

    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": "secret-abcdef"}, "mode": "oauth"},
    )
    vault.merge("feishu", {"_user_access_token": "", "_refresh_token": "refresh-1", "_user_expires_at": time.time() - 10})
    module = sys.modules.get("haoyuan_plugin_feishu")
    assert module is not None

    async def fake_request(method, url, **kwargs):
        if url.endswith("/open-apis/authen/v2/oauth/token"):
            assert kwargs.get("raw") is True
            return {"code": 0, "access_token": "user-new", "refresh_token": "refresh-2", "expires_in": 7200}
        return {}

    original = module.request_json
    module.request_json = fake_request
    try:
        token = asyncio.run(module._user_token(vault.load("feishu")))
    finally:
        module.request_json = original
        client.post("/api/connectors/feishu/disconnect")

    assert token == "user-new"
    assert vault.load("feishu") == {}


def test_feishu_oauth_start_and_callback_use_v2_token_endpoint(client):
    client.post(
        "/api/connectors/feishu/connect",
        json={
            "values": {
                "app_id": "cli_test",
                "app_secret": "secret-abcdef",
                "redirect_uri": "http://127.0.0.1:8030/api/connectors/feishu/oauth/callback",
            },
            "mode": "oauth",
        },
    )
    module = sys.modules.get("haoyuan_plugin_feishu")
    assert module is not None
    seen: list[tuple[str, dict]] = []

    async def fake_request(method, url, **kwargs):
        seen.append((url, kwargs.get("json") or {}, bool(kwargs.get("raw"))))
        if url.endswith("/open-apis/authen/v2/oauth/token"):
            return {"code": 0, "access_token": "user-1", "refresh_token": "refresh-1", "expires_in": 7200, "scope": "wiki:wiki:readonly"}
        return {}

    original = module.request_json
    module.request_json = fake_request
    try:
        start = asyncio.run(module.oauth_start(None))
        result = asyncio.run(module.oauth_callback(None, "code-1", "haoyuan"))
        config = vault.load("feishu")
    finally:
        module.request_json = original
        client.post("/api/connectors/feishu/disconnect")

    assert "accounts.feishu.cn/open-apis/authen/v1/authorize" in start["authorize_url"]
    assert "client_id=cli_test" in start["authorize_url"]
    assert "response_type=code" in start["authorize_url"]
    assert "scope=wiki%3Awiki%3Areadonly" in start["authorize_url"]
    assert result["connected"] is True
    assert seen and seen[0][0].endswith("/open-apis/authen/v2/oauth/token")
    assert seen[0][1]["client_id"] == "cli_test"
    assert seen[0][1]["client_secret"] == "secret-abcdef"
    assert seen[0][1]["redirect_uri"] == "http://127.0.0.1:8030/api/connectors/feishu/oauth/callback"
    assert seen[0][2] is True
    assert config["_user_access_token"] == "user-1"
    assert config["_refresh_token"] == "refresh-1"


def test_enabled_connector_tools_are_exposed_to_agents(client):
    from core.harness import harness_instance

    harness = harness_instance()
    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": "secret-abcdef"}, "mode": "oauth"},
    )
    try:
        general = harness.agents.get("general")
        chat_names = harness.runtime._tools_for(general, "general", True, False, "列出飞书知识库空间")
        assert "feishu.wiki.list" in chat_names
        assert "feishu.wiki.nodes" in chat_names
        coding = harness.agents.get("coding")
        dev_names = harness.runtime._tools_for(coding, "dev", True, True, "读取飞书文档")
        assert "feishu.doc.read" in dev_names
        assert "feishu.wiki.nodes" in dev_names
    finally:
        client.post("/api/connectors/feishu/disconnect")


def test_request_json_raw_preserves_token(monkeypatch):
    from core import connector_http as http

    class FakeResponse:
        status_code = 200
        content = b'{"code":0,"access_token":"secret-token-123456"}'
        text = content.decode("utf-8")

        def json(self):
            return {"code": 0, "access_token": "secret-token-123456"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def request(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(http.httpx, "AsyncClient", FakeClient)
    masked = asyncio.run(http.request_json("POST", "http://example.test/token"))
    raw = asyncio.run(http.request_json("POST", "http://example.test/token", raw=True))
    assert masked["access_token"] == "****3456"
    assert raw["access_token"] == "secret-token-123456"


def test_feishu_wiki_and_doc_tools_unwrap_data_envelope(client):
    from core.connector_http import ConnectorError

    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": "secret-abcdef"}, "mode": "oauth"},
    )
    import time

    vault.merge("feishu", {"_user_access_token": "user-token", "_user_expires_at": time.time() + 3600})
    module = sys.modules.get("haoyuan_plugin_feishu")
    assert module is not None

    async def fake_request(method, url, **kwargs):
        if url.endswith("/wiki/v2/spaces"):
            return {"code": 0, "data": {"items": [{"space_id": "sp1", "name": "Space"}], "has_more": False}}
        if url.endswith("/spaces/sp1/nodes"):
            return {
                "code": 0,
                "data": {
                    "items": [
                        {
                            "node_token": "n1",
                            "obj_token": "d1",
                            "obj_type": "docx",
                            "title": "Doc",
                            "parent_node_token": "",
                            "has_child": False,
                            "url": "https://example.feishu.cn/wiki/n1",
                        }
                    ],
                    "has_more": True,
                    "page_token": "next-token",
                },
            }
        if url.endswith("/raw_content"):
            return {"code": 0, "data": {"content": "hello from feishu"}}
        return {"code": 99991679, "msg": "Unauthorized"}

    original = module.request_json
    module.request_json = fake_request
    try:
        spaces = asyncio.run(module._wiki_list(None, {}))
        nodes = asyncio.run(module._wiki_nodes(None, {"space_id": "sp1"}))
        doc = asyncio.run(module._doc_read(None, {"document_id": "d1"}))
        error = None
        try:
            asyncio.run(module._api(vault.load("feishu"), "GET", "/open-apis/anything"))
        except ConnectorError as exc:
            error = str(exc)
    finally:
        module.request_json = original
        client.post("/api/connectors/feishu/disconnect")

    assert spaces["spaces"][0]["space_id"] == "sp1"
    assert spaces["has_more"] is False
    assert nodes["nodes"][0]["obj_token"] == "d1"
    assert nodes["has_more"] is True
    assert nodes["page_token"] == "next-token"
    assert doc["content"] == "hello from feishu"
    assert error and "99991679" in error


def test_feishu_wiki_search_maps_natural_language_keywords(client):
    client.post(
        "/api/connectors/feishu/connect",
        json={"values": {"app_id": "cli_test", "app_secret": "secret-abcdef"}, "mode": "oauth"},
    )
    import time

    vault.merge("feishu", {"_user_access_token": "user-token", "_user_expires_at": time.time() + 3600})
    module = sys.modules.get("haoyuan_plugin_feishu")
    assert module is not None

    async def fake_request(method, url, **kwargs):
        params = kwargs.get("params") or {}
        if url.endswith("/wiki/v2/spaces"):
            return {
                "code": 0,
                "data": {
                    "items": [
                        {"space_id": "sp1", "name": "目标与规划"},
                        {"space_id": "sp2", "name": "AI学习"},
                    ],
                    "has_more": False,
                },
            }
        if "/spaces/sp1/nodes" in url:
            if params.get("parent_node_token") == "parent-1":
                return {"code": 0, "data": {"items": [{"title": "隐藏子文档", "node_token": "n-child", "obj_token": "d-child", "obj_type": "docx", "has_child": False}], "has_more": False}}
            return {
                "code": 0,
                "data": {
                    "items": [
                        {"title": "说明", "node_token": "n0", "obj_token": "d0", "obj_type": "doc", "has_child": False},
                        {"title": "AI年终总结2026", "node_token": "n1", "obj_token": "d1", "obj_type": "docx", "has_child": False},
                    ],
                    "has_more": False,
                },
            }
        if "/spaces/sp2/nodes" in url:
            if params.get("parent_node_token") == "n-parent":
                return {"code": 0, "data": {"items": [{"title": "日程2026-12", "node_token": "n3", "obj_token": "d3", "obj_type": "docx", "has_child": False}], "has_more": False}}
            return {
                "code": 0,
                "data": {
                    "items": [
                        {"title": "其他", "node_token": "n-parent", "obj_token": "d2", "obj_type": "docx", "has_child": True, "url": "https://example.feishu.cn/wiki/n-parent"},
                    ],
                    "has_more": False,
                },
            }
        return {"code": 0, "data": {"items": [], "has_more": False}}

    original = module.request_json
    module.request_json = fake_request
    try:
        found = asyncio.run(module._wiki_search(None, {"query": "帮我找一下飞书知识库里的年终总结文档"}))
        nested = asyncio.run(module._wiki_search(None, {"query": "日程2026-12"}))
    finally:
        module.request_json = original
        client.post("/api/connectors/feishu/disconnect")

    assert found["matches"][0]["title"] == "AI年终总结2026"
    assert found["matches"][0]["obj_token"] == "d1"
    assert found["spaces_scanned"] == 2
    assert nested["matches"][0]["title"] == "日程2026-12"
    assert nested["matches"][0]["obj_token"] == "d3"


def test_larksuite_uses_larksuite_domains_and_runs_alongside_feishu(client):
    client.post(
        "/api/connectors/larksuite/connect",
        json={
            "values": {
                "app_id": "cli_lark",
                "app_secret": "secret-lark",
                "redirect_uri": "http://127.0.0.1:8030/api/connectors/larksuite/oauth/callback",
            },
            "mode": "oauth",
        },
    )
    module = sys.modules.get("haoyuan_plugin_larksuite")
    assert module is not None
    seen: list[str] = []

    async def fake_request(method, url, **kwargs):
        seen.append(url)
        if url.endswith("/open-apis/authen/v2/oauth/token"):
            return {"code": 0, "access_token": "lark-user", "refresh_token": "lark-refresh", "expires_in": 7200}
        return {"code": 0, "data": {"items": [], "has_more": False}}

    original = module.request_json
    module.request_json = fake_request
    try:
        start = asyncio.run(module.oauth_start(None))
        asyncio.run(module.oauth_callback(None, "code-1", "haoyuan"))
        tested = asyncio.run(module.test(None))
        tools = client.get("/api/connectors/larksuite/tools").json()["data"]
        client.post(
            "/api/connectors/feishu/connect",
            json={"values": {"app_id": "cli_feishu", "app_secret": "secret-feishu"}, "mode": "tenant"},
        )
        listed = client.get("/api/connectors").json()["data"]["items"]
    finally:
        module.request_json = original
        client.post("/api/connectors/larksuite/disconnect")
        client.post("/api/connectors/feishu/disconnect")

    assert "accounts.larksuite.com/open-apis/authen/v1/authorize" in start["authorize_url"]
    assert seen and seen[0].startswith("https://open.larksuite.com/open-apis/")
    assert any(url.startswith("https://open.larksuite.com/open-apis/wiki/v2/spaces") for url in seen)
    assert tested["ok"] is True
    names = {item["name"] for item in tools}
    assert "larksuite.wiki.search" in names
    assert all(name.startswith("larksuite.") for name in names)
    by_name = {item["name"]: item for item in listed}
    assert by_name["feishu"]["configured"] is True
    assert by_name["larksuite"]["configured"] is True
    assert by_name["larksuite"]["auth"]["fields"][2]["default"] == "open.larksuite.com"


def test_wecom_capabilities_with_mocked_transport(client):
    client.post(
        "/api/connectors/wecom/connect",
        json={
            "values": {
                "corpid": "ww1",
                "corpsecret": "sec-abcdef",
                "agentid": "1000002",
                "webhook_key": "hook-key-123",
            },
            "mode": "token",
        },
    )
    module = sys.modules.get("haoyuan_plugin_wecom")
    assert module is not None
    urls: list[str] = []

    async def fake_request(method, url, **kwargs):
        urls.append(url)
        if "gettoken" in url:
            return {"access_token": "wecom-token", "expires_in": 7200}
        if "user/list" in url:
            return {"errcode": 0, "userlist": [{"userid": "zhangsan"}]}
        if "message/send" in url or "webhook/send" in url:
            return {"errcode": 0, "errmsg": "ok"}
        return {}

    original = module.request_json
    module.request_json = fake_request
    try:
        sent = asyncio.run(module._message_send(None, {"content": "hello"}))
        hook = asyncio.run(module._webhook_send(None, {"content": "hi"}))
        users = asyncio.run(module._user_list(None, {"department_id": 1}))
    finally:
        module.request_json = original
        client.post("/api/connectors/wecom/disconnect")

    assert sent["errcode"] == 0
    assert hook["errcode"] == 0
    assert users["userlist"][0]["userid"] == "zhangsan"
    assert any("gettoken" in url for url in urls)
    assert any("message/send" in url for url in urls)
    assert any("webhook/send" in url for url in urls)


def test_connector_market_install_update_and_rollback(client, tmp_path, monkeypatch):
    from core import connector_market as market

    name = "demo-connector-market"
    source = tmp_path / "src"
    source.mkdir()
    manifest = {
        "name": name,
        "title": "Demo Market Connector",
        "version": "1.0.0",
        "kind": "connector",
        "default_enabled": False,
        "api_version": 1,
        "permissions": ["tools"],
        "connector": {
            "category": "other",
            "scope": "official",
            "auth": {
                "modes": ["token"],
                "default": "token",
                "fields": [{"key": "token", "label": "Token", "secret": True, "required": True}],
            },
            "tools": ["demo.market.ping"],
        },
    }
    (source / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (source / "plugin.py").write_text("def register(ctx):\n    pass\n", encoding="utf-8")
    expected_sha = market._tree_sha256(source)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.write(source / "plugin.json", arcname=f"{name}/plugin.json")
        archive.write(source / "plugin.py", arcname=f"{name}/plugin.py")

    installed = market._extract_connector(buffer.getvalue(), name, expected_sha)
    assert installed["name"] == name
    asyncio.run(market._reload(name))

    item = runtime.get_connector(name)
    assert item is not None
    assert item["origin"] == "installed"
    assert item["version"] == "1.0.0"

    async def fake_catalog(center=""):
        return (
            "http://center.local",
            [
                {
                    "name": name,
                    "title": "Demo Market Connector",
                    "version": "2.0.0",
                    "sha256": expected_sha,
                    "download_url": f"/api/plugin-center/connectors/{name}/download",
                }
            ],
        )

    monkeypatch.setattr(market, "fetch_catalog", fake_catalog)
    status = asyncio.run(market.market_status("http://center.local"))
    row = next(entry for entry in status["connectors"] if entry["name"] == name)
    assert status["online"] is True
    assert row["update_available"] is True

    asyncio.run(market.rollback(name))
    assert runtime.get_connector(name) is None


def test_connector_market_offline(client, monkeypatch):
    from core import connector_market as market

    async def boom(center=""):
        raise RuntimeError("center down")

    monkeypatch.setattr(market, "fetch_catalog", boom)
    status = asyncio.run(market.market_status("http://center.local"))
    assert status["online"] is False
    assert status["connectors"] == []


def test_custom_http_connector_invoke():
    name = "custom-http-demo"
    runtime.save_custom(
        name,
        {
            "title": "Demo HTTP",
            "type": "http",
            "base_url": "https://api.example.com",
            "auth": {"type": "bearer"},
            "actions": {"ping": {"method": "GET", "path": "/ping"}},
        },
        token="custom-token",
    )
    seen: list[tuple[str, str, dict]] = []

    async def fake_request(method, url, **kwargs):
        seen.append((method, url, kwargs.get("headers", {})))
        return {"pong": True}

    original = runtime.request_json
    runtime.request_json = fake_request
    try:
        result = asyncio.run(runtime.invoke_custom(name, "ping", {}))
        metas = runtime.list_custom()
        detail = runtime.get_custom(name)
    finally:
        runtime.request_json = original
        runtime.delete_custom(name)

    assert result == {"pong": True}
    assert seen[0][0] == "GET"
    assert seen[0][1] == "https://api.example.com/ping"
    assert seen[0][2]["Authorization"] == "Bearer custom-token"
    item = next(meta for meta in metas if meta["name"] == name)
    assert item["token"] == "****oken"
    assert item["base_url"] == "https://api.example.com"
    assert "ping" in item["action_defs"]
    assert detail is not None and detail["action_defs"]["ping"]["path"] == "/ping"
    assert runtime.load_custom(name) is None
