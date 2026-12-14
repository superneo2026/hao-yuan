from __future__ import annotations

from core import capabilities


def test_capability_registry_serves_last_good_on_failure():
    registry = capabilities.CapabilityRegistry()
    state = {"fail": False}

    class Provider:
        def snapshot(self):
            if state["fail"]:
                raise RuntimeError("boom")
            return {"roles": [{"name": "a"}], "teams": [{"name": "t"}]}

    registry.register("roles", Provider())
    first = registry.snapshot("roles")
    assert first["roles"][0]["name"] == "a"

    # A provider failure must fall back to the last good snapshot and report degraded.
    state["fail"] = True
    degraded = registry.snapshot("roles")
    assert degraded == first
    health = registry.health()
    assert health["status"] == "degraded"
    assert health["modules"]["roles"]["status"] == "degraded"
    assert health["modules"]["roles"]["roles"] == 1

    # Recovery flips the status back to ok.
    state["fail"] = False
    registry.snapshot("roles")
    assert registry.health()["status"] == "ok"


def test_capabilities_health_endpoint(client):
    response = client.get("/api/capabilities/health")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    modules = body["data"]["modules"]
    assert "roles" in modules
    assert modules["roles"]["status"] == "ok"
    assert modules["roles"]["roles"] >= 1
    assert modules["roles"]["teams"] >= 1
