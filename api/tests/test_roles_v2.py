from __future__ import annotations


def _create(client, payload):
    response = client.post("/api/roles/create", json=payload)
    assert response.status_code == 200
    return response.json()


def test_role_spec_roundtrip_and_try(client):
    body = _create(
        client,
        {
            "type": "role",
            "name": "spec-role",
            "display_name": "规格角色",
            "description": "带模型与技能的角色",
            "instructions": "你是规格专家。",
            "model": "fast",
            "skills": ["research", "writing"],
            "knowledge": ["kb-1"],
            "tools": ["read_file", "grep"],
            "memory": True,
            "effort": "low",
            "temperature": 0.2,
        },
    )
    assert body["code"] == 200
    assert body["data"]["model"] == "fast"
    assert body["data"]["skills"] == ["research", "writing"]
    assert body["data"]["memory"] is True

    detail = client.get("/api/roles/role/spec-role").json()["data"]
    assert detail["model"] == "fast"
    assert detail["skills"] == ["research", "writing"]
    assert detail["temperature"] == 0.2
    assert detail["instructions"] == "你是规格专家。"

    preview = client.post("/api/roles/role/spec-role/try").json()
    assert preview["code"] == 200
    assert preview["data"]["kind"] == "role"
    assert "read_file" in preview["data"]["tools"]
    assert preview["data"]["issues"] == []


def test_role_versions_and_rollback(client):
    _create(
        client,
        {
            "type": "role",
            "name": "versioned-role",
            "display_name": "第一版",
            "instructions": "v1",
        },
    )
    updated = client.put(
        "/api/roles/role/versioned-role",
        json={"type": "role", "display_name": "第二版", "instructions": "v2"},
    ).json()
    assert updated["code"] == 200
    assert updated["data"]["version"] != "1.0.0"

    versions = client.get("/api/roles/role/versioned-role/versions").json()["data"]["versions"]
    assert versions, "an update must snapshot the previous version"
    first = versions[-1]

    again = client.put(
        "/api/roles/role/versioned-role",
        json={"type": "role", "display_name": "第三版", "instructions": "v3"},
    ).json()
    assert again["code"] == 200

    rolled = client.post(
        "/api/roles/role/versioned-role/rollback", json={"version": first["id"]}
    ).json()
    assert rolled["code"] == 200
    detail = client.get("/api/roles/role/versioned-role").json()["data"]
    assert detail["display_name"] == "第一版"
    assert detail["instructions"] == "v1"


def test_team_duties_process_validation_and_references(client):
    _create(client, {"type": "role", "name": "ref-role", "display_name": "被引用角色"})

    invalid = _create(
        client,
        {"type": "team", "name": "bad-team", "display_name": "坏团", "lead": "coding", "members": []},
    )
    assert invalid["code"] == 400

    team = _create(
        client,
        {
            "type": "team",
            "name": "duty-team",
            "display_name": "职责团",
            "lead": "ref-role",
            "members": ["ref-role", "general"],
            "duties": {"ref-role": "负责统筹", "general": "负责调研"},
            "process": "hierarchical",
            "team_instructions": "先调研再交付。",
            "success_criteria": ["有结论", "有引用"],
        },
    )
    assert team["code"] == 200
    assert team["data"]["team"]["process"] == "hierarchical"
    assert team["data"]["team"]["duties"]["ref-role"] == "负责统筹"

    preview = client.post("/api/roles/team/duty-team/try").json()["data"]
    assert preview["kind"] == "team"
    assert preview["process"] == "hierarchical"
    duties = {member["name"]: member["duty"] for member in preview["members"]}
    assert duties["ref-role"] == "负责统筹"

    refs = client.get("/api/roles/role/ref-role/references").json()["data"]["teams"]
    assert any(item["name"] == "duty-team" for item in refs)

    blocked = client.delete("/api/roles/role/ref-role").json()
    assert blocked["code"] == 409
    assert blocked["data"]["references"]

    forced = client.delete("/api/roles/role/ref-role?force=true").json()
    assert forced["code"] == 200


def test_team_clone_and_builtin_try(client):
    cloned = client.post(
        "/api/roles/clone", json={"source": "dev-team", "to": "dev-team-copy", "type": "team"}
    ).json()
    assert cloned["code"] == 200
    assert cloned["data"]["name"] == "dev-team-copy"
    assert cloned["data"]["team"]

    preview = client.post("/api/roles/team/dev-team/try").json()
    assert preview["code"] == 200
    assert preview["data"]["kind"] == "team"
    assert preview["data"]["members"]
