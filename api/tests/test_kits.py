from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[1] / "plugins"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_kit_manifests_and_skills_present():
    expected = {
        "web-delivery": (
            "static-server.mjs",
            "self-test.mjs",
            "vue-static/src/components/HeroSection.vue",
            "vue-static/src/components/GallerySection.vue",
        ),
        "community-kit": ("backend/app.py", "frontend/src/App.vue"),
        "realtime-voice": ("server/model_manager.py", "web/src/realtime.js", "web/src/style.css", "tests/selftest.py"),
    }
    for name, files in expected.items():
        root = PLUGINS / name
        assert (root / "plugin.json").is_file()
        assert (root / "plugin.py").is_file()
        skill_files = list((root / "skills").glob("*.md"))
        assert skill_files, name
        for relative in files:
            assert (root / "templates" / relative).is_file(), f"{name}: {relative}"


def test_web_delivery_templates_have_production_gates():
    root = PLUGINS / "web-delivery" / "templates"
    server = (root / "static-server.mjs").read_text(encoding="utf-8")
    for needle in ("gzipSync", "brotliCompressSync", "Content-Security-Policy",
                   "X-Content-Type-Options", "X-Frame-Options", "immutable", "no-cache"):
        assert needle in server
    hero = (root / "vue-static" / "src" / "components" / "HeroSection.vue").read_text(encoding="utf-8")
    assert "text-wrap: balance" in hero
    gallery = (root / "vue-static" / "src" / "components" / "GallerySection.vue").read_text(encoding="utf-8")
    assert "ArrowRight" in gallery and "Escape" in gallery and "loading=\"lazy\"" in gallery


def test_web_delivery_static_server_serves_gzip_csp_and_immutable_assets(tmp_path):
    root = PLUGINS / "web-delivery" / "templates"
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><html><head><title>kit</title></head><body><h1>Kit</h1></body></html>",
        encoding="utf-8",
    )
    (dist / "assets" / "app.js").write_text("console.log('x');\n" * 200, encoding="utf-8")
    (dist / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    proc = subprocess.Popen(
        ["node", str(root / "static-server.mjs"), str(dist), str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.2)
        else:
            pytest.fail("static server did not start")
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/assets/app.js", headers={"Accept-Encoding": "gzip"}
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
            assert response.headers.get("Content-Encoding") == "gzip"
            assert "immutable" in response.headers.get("Cache-Control", "")
            assert response.headers.get("Content-Security-Policy")
            assert response.headers.get("X-Content-Type-Options") == "nosniff"
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/deep/link", timeout=5) as response:
            assert response.status == 200
            assert "no-cache" in response.headers.get("Cache-Control", "")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/assets/missing.js", timeout=5)
        assert error.value.code == 404
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_community_kit_full_flow(tmp_path, monkeypatch):
    db_path = tmp_path / "community.db"
    monkeypatch.setenv("COMMUNITY_DB", str(db_path))
    monkeypatch.setenv("COMMUNITY_SECRET", "test-secret")
    module = _load(
        PLUGINS / "community-kit" / "templates" / "backend" / "app.py",
        "haoyuan_community_kit_app",
    )
    from fastapi.testclient import TestClient

    app = module.create_app(str(db_path), "test-secret")
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.post("/api/posts", json={"title": "x", "content": "y"}).status_code == 401
    assert client.post("/api/posts", json={"title": "x"}).status_code == 401
    assert client.post("/api/auth/register", json={"username": "alice", "password": "secret1"}).status_code == 200
    assert client.post("/api/auth/register", json={"username": "alice", "password": "secret1"}).status_code == 409

    login = client.post("/api/auth/login", json={"username": "alice", "password": "secret1"})
    assert login.status_code == 200
    token = login.json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/auth/me", headers=headers).json()["data"]["username"] == "alice"
    assert client.post("/api/posts", json={"title": "x", "content": "y"}, headers={"Authorization": "Bearer bad"}).status_code == 401
    assert client.post("/api/posts", json={"title": "x"}, headers=headers).status_code == 422

    created = client.post(
        "/api/posts",
        json={"title": "豪源社区测试", "content": "正文内容", "category_id": 1, "tags": ["测试", "豪源"]},
        headers=headers,
    )
    assert created.status_code == 200
    post_id = created.json()["data"]["id"]
    assert client.get("/api/posts", params={"q": "豪源"}).json()["data"]["total"] >= 1
    assert client.get("/api/posts", params={"tag": "测试"}).json()["data"]["total"] >= 1
    assert client.get("/api/posts", params={"category": "general"}).json()["data"]["total"] >= 1
    assert client.get("/api/posts").json()["data"]["items"]
    assert client.get(f"/api/posts/{post_id}").status_code == 200

    edited = client.patch(
        f"/api/posts/{post_id}",
        json={"title": "豪源社区测试（已编辑）", "content": "正文内容2", "category_id": 1, "tags": ["测试"]},
        headers=headers,
    )
    assert edited.status_code == 200 and "已编辑" in edited.json()["data"]["title"]

    reply = client.post(f"/api/posts/{post_id}/replies", json={"content": "第一条回复"}, headers=headers)
    assert reply.status_code == 200
    reply_id = reply.json()["data"]["id"]
    assert client.post(f"/api/posts/{post_id}/like", headers=headers).json()["data"]["liked"] is True
    assert client.post(f"/api/posts/{post_id}/favorite", headers=headers).json()["data"]["favorited"] is True
    assert client.get("/api/me/favorites", headers=headers).json()["data"]
    assert client.post(f"/api/posts/{post_id}/accept/{reply_id}", headers=headers).status_code == 200
    assert client.get("/api/notifications", headers=headers).status_code == 200
    assert client.get("/api/users/alice").status_code == 200
    assert client.get("/api/users/nobody").status_code == 404
    assert client.get("/api/leaderboard").status_code == 200
    assert client.get("/api/meta").json()["data"]["stats"]["posts"] >= 1

    assert client.post(f"/api/admin/posts/{post_id}/moderate", json={"action": "pin"}, headers=headers).status_code == 403
    admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    admin_headers = {"Authorization": f"Bearer {admin_login.json()['data']['token']}"}
    assert client.post(f"/api/admin/posts/{post_id}/moderate", json={"action": "pin"}, headers=admin_headers).status_code == 200
    assert client.post(f"/api/admin/posts/{post_id}/moderate", json={"action": "feature"}, headers=admin_headers).status_code == 200
    assert client.post(f"/api/admin/posts/{post_id}/moderate", json={"action": "lock"}, headers=admin_headers).status_code == 200
    assert client.post(f"/api/posts/{post_id}/replies", json={"content": "locked"}, headers=headers).status_code == 403
    assert client.delete(f"/api/posts/{post_id}", headers=headers).status_code == 200
    assert client.get(f"/api/posts/{post_id}").status_code == 404


def test_realtime_voice_kit_model_manager_and_white_theme(tmp_path):
    module = _load(
        PLUGINS / "realtime-voice" / "templates" / "server" / "model_manager.py",
        "haoyuan_realtime_model_manager",
    )
    assert module.health(tmp_path)["kws"]["status"] == "disabled"
    directory = module.kws_dir(tmp_path)
    directory.mkdir(parents=True)
    for name in module.KWS_REQUIRED:
        (directory / name).write_bytes(b"onnx")
    module.write_keywords(tmp_path)
    health = module.health(tmp_path)
    assert health["kws"]["status"] == "ready"
    assert health["kws"]["wake_ready"] is True
    assert "你好豪源" in (directory / "keywords.txt").read_text(encoding="utf-8")
    css = (PLUGINS / "realtime-voice" / "templates" / "web" / "src" / "style.css").read_text(encoding="utf-8")
    assert "--bg: #ffffff" in css
    selftest = (PLUGINS / "realtime-voice" / "templates" / "tests" / "selftest.py").read_text(encoding="utf-8")
    assert selftest.count("check(") >= 25


def test_realtime_voice_dedup_merges_client_msg_id():
    realtime = (PLUGINS / "realtime-voice" / "templates" / "web" / "src" / "realtime.js").resolve().as_uri()
    script = (
        f"import {{ createRealtimeStore }} from '{realtime}';"
        "const store = createRealtimeStore();"
        "store.sendUserMessage('hello-unique', () => {});"
        "store.applyEvent('message.saved', {id:'m1', client_msg_id: store.state.messages[0].client_msg_id, role:'user', text:'hello-unique', content:'hello-unique'});"
        "const n1 = store.state.messages.filter(m => m.text === 'hello-unique').length;"
        "store.sendUserMessage('pending-merge', () => {});"
        "store.applyEvent('message.saved', {id:'m2', role:'user', text:'pending-merge', content:'pending-merge'});"
        "const n2 = store.state.messages.filter(m => m.text === 'pending-merge').length;"
        "if (n1 !== 1 || n2 !== 1) { console.error(JSON.stringify({n1, n2, messages: store.state.messages})); process.exit(1); }"
        "console.log('dedup ok');"
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "dedup ok" in result.stdout
