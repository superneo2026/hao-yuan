from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from configs.configs import (
    INSTALLED_CONNECTORS_DIR,
    LOCAL_CONNECTORS_DIR,
    PLUGIN_CATALOG_MAX_BYTES,
    PLUGIN_CENTER_URL,
    PLUGIN_PACKAGE_MAX_BYTES,
    PLUGIN_PACKAGE_MAX_FILES,
    PLUGIN_PACKAGE_MAX_UNCOMPRESSED_BYTES,
)
from core import connector_audit as audit
from core import connector_runtime as runtime
from core import connector_vault as vault
from core.connector_http import ConnectorError
from core.plugin_contract import validate_manifest
from extensions.marketplace import (
    MANIFEST_MAX_BYTES,
    SKIP_DIRS,
    SKIP_NAMES,
    SKIP_SUFFIXES,
    _fetch_limited,
    _is_unsafe_info,
    _same_origin,
    _skip_path,
    _validated_url,
    _zip_prefix,
)


def _version_tuple(value: Any) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", str(value or ""))[:6])


def _newer(candidate: str, current: str) -> bool:
    return _version_tuple(candidate) > _version_tuple(current)


def _tree_sha256(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or _skip_path(path):
            continue
        relative = path.relative_to(directory).as_posix().encode("utf-8")
        size = str(path.stat().st_size).encode("ascii")
        digest.update(relative)
        digest.update(b"\0")
        digest.update(size)
        digest.update(b"\0")
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(64 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
    return digest.hexdigest()


def _center(value: str = "") -> str:
    return _validated_url(value or PLUGIN_CENTER_URL, "扩展中心地址")


async def fetch_catalog(center: str = "") -> tuple[str, list[dict[str, Any]]]:
    url = _center(center)
    body = await _fetch_limited(
        f"{url}/api/plugin-center/connectors",
        PLUGIN_CATALOG_MAX_BYTES,
        6.0,
        "连接器目录",
    )
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise ConnectorError("连接器目录返回了无效的 JSON") from exc
    if isinstance(payload, dict) and payload.get("code") not in (None, 200):
        raise ConnectorError(payload.get("message") or "连接器目录返回错误")
    data = payload.get("data") if isinstance(payload, dict) else payload
    items = data.get("connectors") if isinstance(data, dict) else data
    return url, [item for item in (items or []) if isinstance(item, dict)]


async def market_status(center: str = "") -> dict[str, Any]:
    try:
        url, catalog = await fetch_catalog(center)
    except Exception as exc:
        return {"center_url": center or PLUGIN_CENTER_URL, "online": False, "error": str(exc), "connectors": []}
    local = {item["name"]: item for item in runtime.list_connectors()}
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in catalog:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        seen.add(name)
        current = local.get(name)
        current_version = str((current or {}).get("version") or "")
        market_version = str(entry.get("version") or "")
        items.append(
            {
                **entry,
                "name": name,
                "installed": bool(current),
                "installed_version": current_version,
                "origin": (current or {}).get("origin", ""),
                "update_available": bool(current and _newer(market_version, current_version)),
                "download_url": entry.get("download_url") or f"/api/plugin-center/connectors/{name}/download",
            }
        )
    for name, current in local.items():
        if name in seen:
            continue
        items.append(
            {
                "name": name,
                "title": current.get("title", name),
                "version": current.get("version", ""),
                "installed": True,
                "installed_version": current.get("version", ""),
                "origin": current.get("origin", ""),
                "update_available": False,
                "download_url": "",
            }
        )
    items.sort(key=lambda item: item["name"])
    return {"center_url": url, "online": True, "error": "", "connectors": items}


def _extract_connector(
    data: bytes,
    expected_name: str,
    expected_sha256: str,
    root: str | Path | None = None,
) -> dict[str, Any]:
    if not data:
        raise ConnectorError("连接器包为空")
    if len(data) > PLUGIN_PACKAGE_MAX_BYTES:
        raise ConnectorError("连接器包超过大小限制")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ConnectorError("无法识别连接器包，请使用 zip 文件") from exc
    infos = archive.infolist()
    if len(infos) > PLUGIN_PACKAGE_MAX_FILES:
        raise ConnectorError("连接器包文件数量超过限制")
    if sum(max(0, info.file_size) for info in infos) > PLUGIN_PACKAGE_MAX_UNCOMPRESSED_BYTES:
        raise ConnectorError("连接器包解压后超过大小限制")
    names = [info.filename.replace("\\", "/") for info in infos if not info.is_dir()]
    prefix = _zip_prefix(names)
    target_root = Path(root) if root else Path(INSTALLED_CONNECTORS_DIR)
    target_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".haoyuan-connector-", dir=str(target_root.parent)))
    try:
        written = 0
        for info in infos:
            raw = info.filename.replace("\\", "/")
            if info.is_dir() or not raw.startswith(prefix):
                continue
            relative = raw[len(prefix):]
            if not relative:
                continue
            if _is_unsafe_info(info):
                raise ConnectorError("连接器包包含不安全的符号链接或加密文件")
            target = Path(relative)
            if target.is_absolute() or ".." in target.parts or any(":" in part for part in target.parts):
                raise ConnectorError("连接器包包含不安全的路径")
            if any(part in SKIP_DIRS for part in target.parts):
                continue
            if target.name in SKIP_NAMES or target.name.startswith(".env."):
                continue
            if target.suffix.lower() in SKIP_SUFFIXES:
                continue
            destination = staging / target
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, destination.open("wb") as handle:
                while True:
                    chunk = source.read(64 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > PLUGIN_PACKAGE_MAX_UNCOMPRESSED_BYTES:
                        raise ConnectorError("连接器包解压后超过大小限制")
                    handle.write(chunk)
        manifest_path = staging / "plugin.json"
        if not manifest_path.is_file() or manifest_path.stat().st_size > MANIFEST_MAX_BYTES:
            raise ConnectorError("连接器包缺少有效的 plugin.json")
        try:
            raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest = validate_manifest(raw_manifest, staging, "connector")
        except Exception as exc:
            raise ConnectorError(f"plugin.json 不符合契约: {exc}") from exc
        if str(manifest.get("kind") or "") != "connector":
            raise ConnectorError("该包不是连接器")
        if manifest["name"] != expected_name:
            raise ConnectorError(f"连接器名称不匹配: {manifest['name']}")
        expected = str(expected_sha256 or "").strip().lower()
        if expected:
            actual = _tree_sha256(staging)
            if actual != expected:
                raise ConnectorError("连接器包完整性校验失败")
        target = target_root / expected_name
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(staging), str(target))
        staging = None
        return manifest
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


async def _reload(name: str) -> None:
    harness = runtime._harness()
    was_enabled = bool(harness.plugins.enabled.get(name, False))
    if harness.plugins.loaded.get(name):
        routers = harness.plugins.routers_for(name)
        await harness.plugins.unload_one(name)
        harness.unmount_plugin_routers(routers)
        harness.plugins.routers.pop(name, None)
    for mapping in (
        harness.plugins.manifests,
        harness.plugins.sources,
        harness.plugins.enabled,
        harness.plugins.loaded,
        harness.plugins.errors,
    ):
        mapping.pop(name, None)
    harness.plugins.discover()
    if was_enabled and name in harness.plugins.manifests:
        await harness.set_plugin_enabled(name, True)


async def install_update(name: str, center: str = "", sha256: str = "", version: str = "") -> dict[str, Any]:
    url, catalog = await fetch_catalog(center)
    entry = next((item for item in catalog if item.get("name") == name), None)
    if entry is None:
        raise ConnectorError("连接器目录中未找到该连接器")
    download_url = str(entry.get("download_url") or f"/api/plugin-center/connectors/{name}/download")
    download_url = urljoin(f"{url}/", download_url)
    if not _same_origin(url, download_url):
        raise ConnectorError("连接器下载地址必须与扩展中心同源")
    download_url = _validated_url(download_url, "连接器下载地址")
    expected = str(sha256 or entry.get("sha256") or "").strip().lower()
    data = await _fetch_limited(download_url, PLUGIN_PACKAGE_MAX_BYTES, 30.0, "连接器包")
    manifest = _extract_connector(data, name, expected)
    await _reload(name)
    audit.record(name, "market.install", True, f"version={manifest.get('version')}")
    return runtime.get_connector(name) or {}


async def rollback(name: str) -> dict[str, Any]:
    target = Path(INSTALLED_CONNECTORS_DIR) / name
    if target.exists():
        shutil.rmtree(target)
    await _reload(name)
    audit.record(name, "market.rollback", True)
    return runtime.get_connector(name) or {}


async def install_local_package(data: bytes, name: str, sha256: str = "") -> dict[str, Any]:
    manifest = _extract_connector(data, name, sha256, root=LOCAL_CONNECTORS_DIR)
    await _reload(name)
    audit.record(name, "local.install", True, f"version={manifest.get('version')}")
    return runtime.get_connector(name) or {}


async def uninstall(name: str) -> dict[str, Any]:
    targets = [
        Path(INSTALLED_CONNECTORS_DIR) / name,
        Path(LOCAL_CONNECTORS_DIR) / name,
    ]
    existing = [target for target in targets if target.exists()]
    if not existing:
        raise ConnectorError("该连接器不是本地安装版本，无法删除")
    for target in existing:
        shutil.rmtree(target)
    vault.delete(name)
    harness = runtime._harness()
    try:
        await harness.storage.delete_plugin_state(name)
    except Exception:
        pass
    await _reload(name)
    audit.record(name, "market.uninstall", True)
    return {"name": name, "installed": False, "deleted": True}
