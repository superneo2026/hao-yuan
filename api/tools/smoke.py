"""Core happy-path smoke checks for delivered applications.

The render probe answers "does the page paint?"; this module answers "does the
app actually work?". It is intentionally small and dependency-light so the
runtime, web_smoke tool and tests can share one implementation.
"""
from __future__ import annotations

import io
import json
import math
import re
import struct
import wave
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx


def make_test_wav(seconds: float = 1.0, freq: float = 440.0, rate: int = 16000) -> bytes:
    """A deterministic 16k mono PCM WAV fixture for ASR upload checks."""
    frames = int(rate * max(0.2, min(seconds, 5.0)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        payload = bytearray()
        amplitude = 9000
        for index in range(frames):
            value = int(amplitude * math.sin(2.0 * math.pi * freq * index / rate))
            payload.extend(struct.pack("<h", value))
        handle.writeframes(bytes(payload))
    return buffer.getvalue()


def _normalize_base_url(url: str) -> str:
    text = str(url or "").strip()
    if not text:
        return ""
    if not text.lower().startswith(("http://", "https://")):
        return ""
    if not text.endswith("/"):
        text += "/"
    return text


def _check(name: str, ok: bool, detail: str = "", status: int = 0) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail[:400], "status": int(status or 0)}


async def _openapi_paths(client: httpx.AsyncClient, base: str) -> dict[str, Any]:
    for candidate in ("openapi.json", "api/openapi.json"):
        try:
            response = await client.get(urljoin(base, candidate))
            if response.status_code == 200:
                data = response.json()
                paths = data.get("paths") if isinstance(data, dict) else None
                if isinstance(paths, dict):
                    return paths
        except Exception:
            continue
    return {}


def _find_path(paths: dict[str, Any], predicate) -> str:
    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        if predicate(str(path).lower(), {str(key).lower() for key in methods}):
            return str(path)
    return ""


def _infer_type(text: str, openapi_paths: dict[str, Any]) -> str:
    lowered = (text or "").strip().lower()
    if lowered in {"site", "discussion", "realtime"}:
        return lowered
    joined = " ".join(str(path).lower() for path in openapi_paths)
    if "/asr" in joined or "/ws/live" in joined or "/voice" in joined:
        return "realtime"
    if "discussion" in joined or "/topics" in joined or "/posts" in joined:
        return "discussion"
    return "site"


async def _check_realtime(
    client: httpx.AsyncClient, base: str, paths: dict[str, Any], timeout: float, require_ws: bool
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    health_path = _find_path(paths, lambda p, m: "get" in m and p.endswith(("/health", "/api/health"))) or "api/health"
    try:
        health = await client.get(urljoin(base, health_path.lstrip("/")))
        checks.append(
            _check("health", 200 <= health.status_code < 300, f"GET {health_path} -> {health.status_code}", health.status_code)
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("health", False, f"GET {health_path} failed: {type(exc).__name__}: {exc}"))

    asr_path = _find_path(paths, lambda p, m: "post" in m and "asr" in p) or "/api/asr"
    wav = make_test_wav()
    try:
        response = await client.post(
            urljoin(base, asr_path.lstrip("/")),
            files={"file": ("smoke.wav", wav, "audio/wav")},
            timeout=timeout,
        )
        ok = 200 <= response.status_code < 300
        detail = f"POST {asr_path} -> HTTP {response.status_code}"
        text_value: Any = None
        if ok:
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
                    text_value = data.get("text") if isinstance(data, dict) else None
                    if isinstance(text_value, str):
                        detail += f" text={text_value[:60]!r}"
                        if not text_value.strip():
                            ok = False
                            detail += " (empty ASR text)"
            except ValueError:
                body = (response.text or "").strip()
                if not body:
                    ok = False
                    detail += " (empty body)"
        else:
            detail += " " + (response.text or "")[:200]
        checks.append(_check("asr", ok, detail, response.status_code))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("asr", False, f"POST {asr_path} failed: {type(exc).__name__}: {exc}"))

    try:
        missing = await client.get(urljoin(base, "api/__haoyuan_missing_route__"))
        ok = missing.status_code == 404 or (400 <= missing.status_code < 500 and missing.status_code not in (401, 403))
        detail = f"GET /api/__haoyuan_missing_route__ -> HTTP {missing.status_code}"
        if missing.status_code == 200:
            detail += " (unknown API route must not fall back to SPA HTML)"
            ok = False
        checks.append(_check("unknown_api_404", ok, detail, missing.status_code))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("unknown_api_404", False, f"unknown API probe failed: {type(exc).__name__}: {exc}"))

    if require_ws:
        parsed = urlparse(base)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        ws_url = f"{ws_scheme}://{parsed.netloc}/ws/live"
        try:
            from websockets.asyncio.client import connect as ws_connect

            async with ws_connect(ws_url, open_timeout=timeout, close_timeout=2, max_size=1024 * 256) as ws:
                message = await ws.recv()
                ok = bool(str(message).strip())
                detail = f"WS {ws_url} hello received ({len(str(message))} bytes)"
                checks.append(_check("ws_hello", ok, detail))
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("ws_hello", False, f"WS {ws_url} failed: {type(exc).__name__}: {exc}"))
    return checks


async def _check_discussion(
    client: httpx.AsyncClient, base: str, paths: dict[str, Any], timeout: float
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    list_path = _find_path(
        paths,
        lambda p, m: "get" in m
        and "{" not in p
        and ("discussion" in p or "/topics" in p or "/posts" in p or "/threads" in p)
        and not p.endswith(("stats", "search", "health", "meta", "categories")),
    )
    if list_path:
        try:
            response = await client.get(urljoin(base, list_path.lstrip("/")))
            checks.append(
                _check("list", 200 <= response.status_code < 300, f"GET {list_path} -> {response.status_code}", response.status_code)
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("list", False, f"GET {list_path} failed: {type(exc).__name__}: {exc}"))
    detail_path = _find_path(
        paths,
        lambda p, m: "get" in m
        and re.search(r"\{[^}]+\}", p) is not None
        and ("topic" in p or "post" in p or "thread" in p or "discussion" in p),
    )
    if detail_path:
        concrete = re.sub(r"\{[^}]+\}", "999999999", detail_path)
        try:
            response = await client.get(urljoin(base, concrete.lstrip("/")), timeout=timeout)
            status = response.status_code
            body_code = 0
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    body_code = int(payload.get("code") or 0)
            except ValueError:
                pass
            ok = status == 404 or (400 <= status < 500)
            detail = f"GET {concrete} -> HTTP {status}"
            if status == 200 and body_code in (400, 404):
                ok = False
                detail += f" body code={body_code} (HTTP 200 error semantics: use HTTP 4xx)"
            elif status == 200 and not body_code:
                ok = False
                detail += " (nonexistent resource returned HTTP 200)"
            checks.append(_check("not_found_semantics", ok, detail, status))
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("not_found_semantics", False, f"GET {concrete} failed: {type(exc).__name__}: {exc}"))
    create_path = _find_path(
        paths,
        lambda p, m: "post" in m
        and "{" not in p
        and ("topic" in p or "post" in p or "thread" in p or "discussion" in p),
    )
    if create_path:
        try:
            response = await client.post(
                urljoin(base, create_path.lstrip("/")),
                json={"title": "", "content": ""},
                timeout=timeout,
            )
            status = response.status_code
            body_code = 0
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    body_code = int(payload.get("code") or 0)
            except ValueError:
                pass
            ok = 400 <= status < 500
            detail = f"POST {create_path} invalid payload -> HTTP {status}"
            if status == 200 and body_code in (400, 404, 422):
                ok = False
                detail += f" body code={body_code} (HTTP 200 error semantics: use HTTP 4xx)"
            elif status == 200:
                ok = False
                detail += " (invalid payload accepted with HTTP 200)"
            checks.append(_check("invalid_input_semantics", ok, detail, status))
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("invalid_input_semantics", False, f"POST {create_path} failed: {type(exc).__name__}: {exc}"))
    try:
        missing = await client.get(urljoin(base, "api/__haoyuan_missing_route__"))
        ok = missing.status_code == 404 or (400 <= missing.status_code < 500 and missing.status_code not in (401, 403))
        detail = f"GET /api/__haoyuan_missing_route__ -> HTTP {missing.status_code}"
        if missing.status_code == 200:
            detail += " (unknown API route must not fall back to SPA HTML)"
            ok = False
        checks.append(_check("unknown_api_404", ok, detail, missing.status_code))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("unknown_api_404", False, f"unknown API probe failed: {type(exc).__name__}: {exc}"))
    if not checks:
        checks.append(_check("discussion_endpoints", False, "no discussion API endpoints discovered under openapi.json"))
    return checks


async def _check_site(client: httpx.AsyncClient, base: str, paths: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    try:
        response = await client.get(base)
        body = response.text or ""
        ok = 200 <= response.status_code < 300 and len(body.strip()) > 0
        detail = f"GET / -> HTTP {response.status_code}, {len(body)} bytes"
        checks.append(_check("page", ok, detail, response.status_code))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("page", False, f"GET / failed: {type(exc).__name__}: {exc}"))
    health_path = _find_path(paths, lambda p, m: "get" in m and p.endswith(("/health", "/api/health")))
    if health_path:
        try:
            response = await client.get(urljoin(base, health_path.lstrip("/")))
            checks.append(
                _check("health", 200 <= response.status_code < 300, f"GET {health_path} -> {response.status_code}", response.status_code)
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("health", False, f"GET {health_path} failed: {type(exc).__name__}: {exc}"))
    return checks


async def run_app_smoke(
    app_type: str,
    base_url: str,
    *,
    timeout: float = 8.0,
    require_ws: bool = True,
) -> dict[str, Any]:
    base = _normalize_base_url(base_url)
    if not base:
        return {
            "ok": False,
            "app_type": app_type or "auto",
            "base_url": base_url or "",
            "issues": ["base_url must start with http:// or https://"],
            "checks": [],
            "verified": {},
        }
    try:
        timeout = max(1.0, min(float(timeout or 8.0), 30.0))
    except (TypeError, ValueError):
        timeout = 8.0
    checks: list[dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False, follow_redirects=True) as client:
            paths = await _openapi_paths(client, base)
            kind = _infer_type(app_type, paths)
            if kind == "realtime":
                checks.extend(await _check_realtime(client, base, paths, timeout, require_ws))
            elif kind == "discussion":
                checks.extend(await _check_discussion(client, base, paths, timeout))
            else:
                checks.extend(await _check_site(client, base, paths))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("connect", False, f"{type(exc).__name__}: {exc}"))
        kind = _infer_type(app_type, {})
    issues = [f"{item['name']}: {item['detail']}" for item in checks if not item.get("ok")]
    verified: dict[str, Any] = {}
    for item in checks:
        name = item["name"]
        if name in ("health", "asr", "page", "list") and item.get("status"):
            verified[name] = item["status"]
        elif name in ("ws_hello", "not_found_semantics", "invalid_input_semantics"):
            verified[name] = bool(item.get("ok"))
    return {
        "ok": bool(checks) and not issues,
        "app_type": kind,
        "base_url": base,
        "checks": checks,
        "issues": issues,
        "verified": verified,
        "summary": "all core checks passed" if checks and not issues else "; ".join(issues)[:600],
    }
