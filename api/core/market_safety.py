"""Shared package safety helpers for plugin/connector marketplaces.

Lives in ``core`` so both the kernel connector installer and the extension
marketplace can share URL/archive validation without ``core`` importing
``extensions``.
"""
from __future__ import annotations

import stat
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx

SKIP_DIRS = {"__pycache__", ".git", "node_modules", ".pytest_cache", ".mypy_cache", "dist", "build"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".swp", ".tmp", ".pem", ".key", ".p12", ".pfx"}
SKIP_NAMES = {".env", ".env.local", ".env.production", ".env.development", "id_rsa", "id_ed25519"}
MANIFEST_MAX_BYTES = 256 * 1024
BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal"}


def _validated_url(value: str, label: str = "扩展中心地址") -> str:
    text = str(value or "").strip()
    parsed = urlsplit(text)
    try:
        hostname = parsed.hostname or ""
        parsed.port
    except ValueError as exc:
        raise ValueError(f"{label}无效") from exc
    if parsed.scheme not in {"http", "https"} or not hostname:
        raise ValueError(f"{label}无效")
    if parsed.username or parsed.password:
        raise ValueError(f"{label}不能包含认证信息")
    if hostname.lower() in BLOCKED_HOSTS:
        raise ValueError(f"{label}不可指向云元数据服务")
    return text.rstrip("/")


def _same_origin(left: str, right: str) -> bool:
    a = urlsplit(left)
    b = urlsplit(right)

    def port(parsed) -> int:
        return parsed.port or (443 if parsed.scheme == "https" else 80)

    return (
        a.scheme == b.scheme
        and (a.hostname or "").lower() == (b.hostname or "").lower()
        and port(a) == port(b)
    )


async def _fetch_limited(url: str, limit: int, timeout: float, label: str) -> bytes:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > limit:
                raise ValueError(f"{label}超过大小限制")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > limit:
                    raise ValueError(f"{label}超过大小限制")
                data.extend(chunk)
    return bytes(data)


def _zip_prefix(names: list[str]) -> str:
    candidates = [name for name in names if name.rstrip("/").endswith("plugin.json")]
    if not candidates:
        raise ValueError("插件包中缺少 plugin.json")
    candidates.sort(key=lambda name: name.count("/"))
    chosen = candidates[0]
    if chosen.count("/") > 1:
        raise ValueError("plugin.json 必须位于压缩包根目录或唯一的一级目录中")
    return chosen[: -len("plugin.json")]


def _is_unsafe_info(info: zipfile.ZipInfo) -> bool:
    if info.flag_bits & 0x1:
        return True
    mode = info.external_attr >> 16
    return stat.S_ISLNK(mode)


def _skip_path(path: Path) -> bool:
    if path.is_symlink():
        return True
    if any(part in SKIP_DIRS for part in path.parts):
        return True
    if path.name in SKIP_NAMES or path.name.startswith(".env."):
        return True
    return path.suffix.lower() in SKIP_SUFFIXES
