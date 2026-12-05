from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field

from configs.configs import PLUGIN_PACKAGE_MAX_BYTES, prefix
from core import connector_market as market
from core import connector_runtime as runtime
from core.connector_contract import NAME_RE
from core.connector_http import ConnectorError
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["connectors"])


class ConnectBody(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    mode: str = ""


class ToggleBody(BaseModel):
    enabled: bool = True


class CustomBody(BaseModel):
    name: str
    title: str = ""
    description: str = ""
    category: str = "other"
    type: str = "http"
    base_url: str = ""
    auth: dict[str, Any] = Field(default_factory=dict)
    actions: dict[str, Any] = Field(default_factory=dict)
    mcp: dict[str, Any] = Field(default_factory=dict)
    test: dict[str, Any] = Field(default_factory=dict)
    token: str = ""


class InvokeBody(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


class MarketInstallBody(BaseModel):
    name: str
    center_url: str = ""
    sha256: str = ""
    version: str = ""


def _strip_internal(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if key != "_connector"}


@router.get("/connectors")
async def list_connectors(scope: str = "", category: str = "", q: str = ""):
    items = [_strip_internal(item) for item in runtime.list_connectors(scope, category, q)]
    return ok({"items": items, "categories": runtime.list_categories()})


@router.get("/connectors/categories")
async def list_categories():
    return ok(runtime.list_categories())


@router.get("/connectors/audit")
async def list_audit(limit: int = 100):
    from core import connector_audit as audit

    return ok(audit.read(limit))


@router.get("/connectors/market")
async def connector_market(center: str = ""):
    return ok(await market.market_status(center))


@router.post("/connectors/market/install")
async def connector_market_install(body: MarketInstallBody):
    try:
        item = await market.install_update(body.name, body.center_url, body.sha256, body.version)
        return ok(_strip_internal(item), "连接器已更新")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/upload")
async def upload_connector(file: UploadFile = File(...)):
    filename = (file.filename or "").lower()
    if not filename.endswith(".zip"):
        return fail("请上传 .zip 格式的连接器包", 400)
    data = await file.read(PLUGIN_PACKAGE_MAX_BYTES + 1)
    if not data:
        return fail("上传文件为空", 400)
    if len(data) > PLUGIN_PACKAGE_MAX_BYTES:
        return fail("连接器包超过大小限制", 400)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            manifest_name = next(
                (name for name in archive.namelist() if name.replace("\\", "/").endswith("plugin.json")),
                "",
            )
            if not manifest_name:
                return fail("连接器包中缺少 plugin.json", 400)
            manifest = json.loads(archive.read(manifest_name))
    except (zipfile.BadZipFile, ValueError, KeyError) as exc:
        return fail(f"无法识别连接器包: {exc}", 400)
    if not isinstance(manifest, dict) or str(manifest.get("kind") or "") != "connector":
        return fail("该包不是连接器（plugin.json 需要 kind=connector）", 400)
    name = str(manifest.get("name") or "").strip()
    if not NAME_RE.match(name):
        return fail("连接器名称不合法", 400)
    try:
        item = await market.install_local_package(data, name)
        return ok(_strip_internal(item), "连接器已上传")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(f"上传失败: {exc}", 400)


@router.get("/connectors/custom/list")
async def list_custom():
    return ok(runtime.list_custom())


@router.get("/connectors/custom/{name}")
async def get_custom(name: str):
    item = runtime.get_custom(name)
    if item is None:
        return fail("自定义连接器不存在", 404)
    return ok(item)


@router.post("/connectors/custom/save")
async def save_custom(body: CustomBody):
    try:
        definition = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        name = definition.pop("name")
        token = definition.pop("token", "")
        result = runtime.save_custom(name, definition, token=token)
        return ok(result, "自定义连接器已保存")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.delete("/connectors/custom/{name}")
async def delete_custom(name: str):
    try:
        runtime.delete_custom(name)
        return ok({"name": name, "deleted": True}, "自定义连接器已删除")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/custom/{name}/test")
async def test_custom(name: str):
    try:
        return ok(await runtime.test_custom(name), "连接成功")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/custom/{name}/invoke")
async def invoke_custom(name: str, body: InvokeBody):
    try:
        return ok(await runtime.invoke_custom(name, body.action, body.params))
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.get("/connectors/custom/{name}/mcp/tools")
async def custom_mcp_tools(name: str):
    try:
        return ok(await runtime.mcp_custom_tools(name))
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/custom/{name}/mcp/call")
async def custom_mcp_call(name: str, body: InvokeBody):
    try:
        return ok(await runtime.mcp_custom_call(name, body.action, body.params))
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.get("/connectors/{name}")
async def get_connector(name: str):
    item = runtime.get_connector(name)
    if item is None:
        return fail("连接器不存在", 404)
    return ok(_strip_internal(item))


@router.post("/connectors/{name}/connect")
async def connect(name: str, body: ConnectBody):
    try:
        item = await runtime.connect_connector(name, body.values, body.mode)
        return ok(_strip_internal(item), "连接器已连接")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/{name}/test")
async def test(name: str):
    try:
        return ok(await runtime.test_connector(name), "连接成功")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.get("/connectors/{name}/tools")
async def connector_tools(name: str):
    item = runtime.get_connector(name)
    if item is None:
        return fail("连接器不存在", 404)
    specs = [spec for spec in runtime._harness().tools.list_specs() if spec.source == name]
    return ok(
        [
            {
                "name": spec.name,
                "description": spec.description,
                "readonly": spec.readonly,
                "risk": spec.risk,
                "side_effect": spec.side_effect,
                "confirm": spec.confirm,
            }
            for spec in specs
        ]
    )


@router.post("/connectors/{name}/enable")
async def enable(name: str):
    try:
        item = await runtime.set_enabled(name, True)
        return ok(_strip_internal(item), "连接器已启用")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/{name}/disable")
async def disable(name: str):
    try:
        item = await runtime.set_enabled(name, False)
        return ok(_strip_internal(item), "连接器已停用")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/{name}/toggle")
async def toggle(name: str, body: ToggleBody):
    try:
        item = await runtime.set_enabled(name, body.enabled)
        message = "连接器已启用" if body.enabled else "连接器已停用"
        return ok(_strip_internal(item), message)
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/{name}/disconnect")
async def disconnect(name: str):
    try:
        item = await runtime.disconnect_connector(name)
        return ok(_strip_internal(item), "连接器已断开")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/{name}/rollback")
async def rollback(name: str):
    try:
        item = await market.rollback(name)
        return ok(_strip_internal(item), "已回滚到内置版本")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.post("/connectors/{name}/uninstall")
async def uninstall(name: str):
    try:
        return ok(await market.uninstall(name), "连接器已删除")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.get("/connectors/{name}/oauth/start")
async def oauth_start(name: str):
    try:
        raw = runtime._raw(name)
        if raw is None:
            return fail("连接器不存在", 404)
        module = runtime._module(name)
        context = runtime._context(name)
        hook = getattr(module, "oauth_start", None) if module else None
        if not callable(hook):
            return fail("该连接器不支持 OAuth", 400)
        return ok(await runtime._await(hook(context)))
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)


@router.get("/connectors/{name}/oauth/callback")
async def oauth_callback(name: str, code: str = "", state: str = ""):
    try:
        module = runtime._module(name)
        context = runtime._context(name)
        hook = getattr(module, "oauth_callback", None) if module else None
        if not callable(hook):
            return fail("该连接器不支持 OAuth", 400)
        return ok(await runtime._await(hook(context, code, state)), "授权成功")
    except (ConnectorError, ValueError, OSError) as exc:
        return fail(str(exc), 400)
