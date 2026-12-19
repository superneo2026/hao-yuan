from __future__ import annotations

import re
from typing import Any

import httpx

_PATTERNS = [
    re.compile(r"(ghp_[A-Za-z0-9]{10,})"),
    re.compile(r"(github_pat_[A-Za-z0-9_]{10,})"),
    re.compile(r"(npm_[A-Za-z0-9]{10,})"),
    re.compile(r"(tenant_access_token[\"']?\s*[:=]\s*[\"']?)([A-Za-z0-9._-]{10,})", re.I),
    re.compile(r"(access_token[\"']?\s*[:=]\s*[\"']?)([A-Za-z0-9._-]{10,})", re.I),
]


SENSITIVE_KEYS = {
    "access_token",
    "refresh_token",
    "app_secret",
    "app_access_token",
    "tenant_access_token",
    "user_access_token",
    "authorization",
    "secret",
    "password",
    "token",
    "api_key",
    "apikey",
}


class ConnectorError(RuntimeError):
    pass


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in SENSITIVE_KEYS:
                text = "" if item is None else str(item)
                cleaned[key] = f"****{text[-4:]}" if len(text) > 4 else "****"
            else:
                cleaned[key] = sanitize(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        return redact(value)
    return value


def redact(text: Any) -> str:
    value = "" if text is None else str(text)
    for pattern in _PATTERNS:
        if pattern.groups == 1:
            value = pattern.sub(lambda m: f"{m.group(1)[:4]}****", value)
        else:
            value = pattern.sub(lambda m: f"{m.group(1)}****", value)
    return value


async def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json: Any = None,
    data: Any = None,
    timeout: float = 30.0,
    raw: bool = False,
    client: httpx.AsyncClient | None = None,
) -> Any:
    try:
        if client is not None:
            response = await client.request(
                method.upper(), url, headers=headers, params=params, json=json, data=data
            )
        else:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as owned:
                response = await owned.request(
                    method.upper(), url, headers=headers, params=params, json=json, data=data
                )
    except httpx.HTTPError as exc:
        raise ConnectorError(f"网络请求失败: {redact(exc)}") from exc
    if response.status_code >= 400:
        detail = redact(response.text)[:500]
        raise ConnectorError(f"HTTP {response.status_code}: {detail}")
    if not response.content:
        return None
    try:
        payload = response.json()
        return payload if raw else sanitize(payload)
    except ValueError:
        return redact(response.text)
