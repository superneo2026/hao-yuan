from __future__ import annotations

import base64
import json
import time

from configs import models as models_mod
from core import context as context_mod
from core import images as chat_images

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII="
)


def _wait_status(client, session_id, statuses=("done", "error"), timeout=8.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        session = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        last = session
        if session["status"] in statuses:
            return session
        time.sleep(0.08)
    raise AssertionError(f"session did not reach {statuses}: {last}")


def _upload(client) -> dict:
    response = client.post(
        "/api/uploads/images",
        files={"file": ("shot.png", _PNG, "image/png")},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["code"] == 200, payload
    return payload["data"]


def test_upload_image_and_fetch(client):
    record = _upload(client)
    assert record["id"].startswith("img_")
    assert record["mime"] == "image/png"
    assert record["url"] == f"/api/uploads/images/{record['id']}"
    fetched = client.get(record["url"])
    assert fetched.status_code == 200
    assert fetched.headers["content-type"].startswith("image/png")
    assert fetched.content == _PNG

    bad = client.post(
        "/api/uploads/images",
        files={"file": ("note.txt", b"not an image", "text/plain")},
    )
    assert bad.status_code == 200
    assert bad.json()["code"] == 400


def test_context_row_builds_multimodal_user_content():
    saved = chat_images.save_image(_PNG, "shot.png", "image/png")
    row = {
        "role": "user",
        "content": "看看这张图",
        "meta": json.dumps({"images": [{"id": saved["id"], "name": "shot.png"}]}),
    }
    message = context_mod._row_to_message(row)
    assert message["role"] == "user"
    content = message["content"]
    assert isinstance(content, list)
    assert content[0] == {"type": "text", "text": "看看这张图"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")

    empty_row = {**row, "content": ""}
    empty_message = context_mod._row_to_message(empty_row)
    assert isinstance(empty_message["content"], list)
    assert empty_message["content"][0]["text"]
    assert empty_message["content"][1]["type"] == "image_url"


def test_send_message_with_image_only_persists_and_builds_context(client):
    record = _upload(client)
    session = client.post("/api/sessions", json={"kind": "general", "title": "image chat"}).json()["data"]
    sid = session["id"]
    response = client.post(
        f"/api/sessions/{sid}/messages",
        json={
            "content": "",
            "images": [{"id": record["id"], "name": record["name"], "mime": record["mime"], "size": record["size"]}],
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["code"] == 200, payload
    assert payload["data"]["meta"]["images"][0]["id"] == record["id"]

    final = _wait_status(client, sid)
    assert final["status"] == "done", final.get("error")
    messages = client.get(f"/api/sessions/{sid}/messages").json()["data"]
    user = next(message for message in messages if message["role"] == "user")
    meta = json.loads(user["meta"])
    assert meta["images"][0]["id"] == record["id"]
    assert any(message["role"] == "assistant" for message in messages)

    events = client.get(f"/api/sessions/{sid}/events").json()["data"]
    saved = [event for event in events if event["type"] == "message.saved" and event["payload"].get("role") == "user"]
    assert saved and saved[0]["payload"]["meta"]["images"][0]["id"] == record["id"]


def test_send_message_rejects_unknown_image(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "bad image"}).json()["data"]
    response = client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"content": "hi", "images": [{"id": "img_missing"}]},
    )
    assert response.status_code == 200
    assert response.json()["code"] == 400


def test_deepseek_flash_defaults_to_vision(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_SUPPORTS_VISION", raising=False)
    conf = models_mod._builtin("deepseek")
    assert conf.supports_vision is True
    presets = {item["name"]: item for item in models_mod.provider_presets()}
    assert presets["deepseek"]["supports_vision"] is True
