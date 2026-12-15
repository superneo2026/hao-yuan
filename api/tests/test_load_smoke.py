from __future__ import annotations

import concurrent.futures
import statistics
import time


def test_sessions_list_latency_smoke(client):
    samples: list[float] = []
    for _ in range(60):
        started = time.perf_counter()
        response = client.get("/api/sessions")
        samples.append((time.perf_counter() - started) * 1000)
        assert response.status_code == 200
    samples.sort()
    p95 = samples[int(len(samples) * 0.95) - 1]
    assert statistics.median(samples) < 150
    assert p95 < 500


def test_health_concurrent_smoke(client):
    def call(_: int) -> int:
        return client.get("/api/health").status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(call, range(24)))
    assert codes == [200] * 24


def test_quality_kits_are_loaded(client):
    health = client.get("/api/health").json()["data"]
    plugins = {item["name"]: item for item in health["plugins"]}
    for name in ("web-delivery", "community-kit", "realtime-voice"):
        assert name in plugins, name
        assert plugins[name]["loaded"] is True, plugins[name]
    assert health["tools"] >= 27
    skills = client.get("/api/skills").json()["data"]
    names = {item["name"] for item in skills if isinstance(item, dict)}
    assert {"web-delivery-kit", "fullstack-community-kit", "realtime-voice-kit", "platform-quality-gate"} <= names
