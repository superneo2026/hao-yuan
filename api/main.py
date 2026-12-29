from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from xml.sax.saxutils import escape

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from configs.configs import (
    APP_NAME,
    APP_VERSION,
    CORS_ORIGIN_REGEX,
    CORS_ORIGINS,
    DATA_DIR,
    SERVER_HOST,
    SERVER_PORT,
    WEB_DIST_DIR,
)
from configs.runtime import resolve_free_port, update_runtime
from configs.secrets import ensure_config_file
from core import update_reminder, updater
from core.harness import harness_instance, init_harness
from core.plugin_middleware import PluginMiddlewareDispatcher
from core.telemetry import telemetry
from extensions import approvals, builders, capabilities, connectors, data, fs, knowledge, marketplace, plugins, roles, sessions, settings, skills, snapshots, supervisor, system, update, uploads, usage
from extensions.terminal import terminal_endpoint, terminal_manager, router as terminal_router
from extensions.ws import ws_endpoint


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Reaching this point means the server booted from the current on-disk code,
    # so any pending "code applied, restart needed" marker is now satisfied.
    updater.clear_applied(DATA_DIR)
    update_reminder.resolve_after_boot(DATA_DIR)
    # 首次启动即生成 ~/.config/haoyuan/config.json，方便用户直接编辑模型配置。
    ensure_config_file()
    harness = await init_harness()
    builders.setup(harness)
    roles.register_installed(harness)
    telemetry.start()
    scheduler = None
    if "pytest" not in sys.modules and os.getenv("HAOYUAN_UPDATE_SCHEDULER", "1").strip() not in {"0", "false", "off"}:
        scheduler = update_reminder.start_scheduler(DATA_DIR)
    try:
        yield
    finally:
        await update_reminder.stop_scheduler(scheduler)
        await telemetry.stop()
        await terminal_manager.shutdown()
        await harness.shutdown()


def _shutdown_grace_seconds() -> int:
    """Drain window for in-flight requests on SIGTERM.

    Long-lived SSE endpoints such as /api/sessions/<id>/stream never finish on
    their own, so an unbounded graceful shutdown keeps the process alive until
    systemd's TimeoutStopSec (90s) SIGKILLs it. That makes every restart or
    redeploy stall and can cut writes mid-flight, so cap the drain window.
    """
    raw = os.getenv("HAOYUAN_SHUTDOWN_GRACE", "").strip()
    if not raw:
        return 10
    try:
        value = int(raw)
    except ValueError:
        return 10
    if value < 0:
        return 10
    # 0 is meaningful: stop at once instead of waiting for in-flight SSE streams.
    return value


harness = harness_instance()
app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

if CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[*CORS_ORIGINS, "null"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["null"],
        allow_origin_regex=CORS_ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

for module in (system, sessions, skills, settings, fs, usage, plugins, marketplace, connectors, builders, approvals, supervisor, snapshots, update, roles, knowledge, data, capabilities, uploads):
    app.include_router(module.router)

app.include_router(terminal_router)

def _plugin_middleware_enabled(name: str) -> bool:
    manifest = harness.plugins.manifests.get(name) or {}
    return bool(manifest.get("always_load")) or bool(harness.plugins.enabled.get(name, False))


app.add_middleware(
    PluginMiddlewareDispatcher,
    specs=lambda: harness.plugin_middlewares,
    is_enabled=_plugin_middleware_enabled,
)

app.add_api_websocket_route("/ws", ws_endpoint)
app.add_api_websocket_route("/ws/terminal", terminal_endpoint)


@app.middleware("http")
async def static_cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/assets/"):
        # Vite asset names are content-hashed, so they can be cached forever.
        response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    elif path in ("/", "/index.html", "/sw.js", "/manifest.webmanifest"):
        # After a deploy, a cached index.html would reference hashed assets that
        # no longer exist (blank screen). Always revalidate the shell and the
        # service worker/manifest.
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.get("/api")
async def api_root():
    return {"code": 200, "data": {"name": APP_NAME, "version": APP_VERSION, "docs": "/docs"}}


@app.get("/api/ready")
async def ready():
    return {"code": 200, "data": {"ready": True, "plugins": harness.plugin_status()}}


def _public_base_url(request: Request) -> str:
    """Request origin with control characters stripped.

    robots.txt / sitemap.xml 里的站点地址来自 Host 头，构造纯文本或 XML 前
    必须去掉换行等控制字符，否则可以注入额外指令。
    """
    raw = str(request.base_url).strip()
    cleaned = "".join(ch for ch in raw if ch.isprintable())
    return cleaned.rstrip("/")


@app.get("/robots.txt", include_in_schema=False)
async def robots_txt(request: Request):
    base = _public_base_url(request)
    return PlainTextResponse(
        "\n".join(
            [
                "User-agent: *",
                "Allow: /",
                "Disallow: /api/",
                "Disallow: /ws",
                "",
                f"Sitemap: {base}/sitemap.xml",
                "",
            ]
        )
    )


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml(request: Request):
    base = _public_base_url(request)
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url><loc>{escape(base)}/</loc></url>\n"
        "</urlset>\n"
    )
    return Response(body, media_type="application/xml")


if (WEB_DIST_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(WEB_DIST_DIR), html=True), name="web")
else:

    @app.get("/")
    async def root():
        return {
            "code": 200,
            "data": {
                "name": APP_NAME,
                "version": APP_VERSION,
                "message": "HaoYuan API is running. Build the web app in web/ or run the Vite dev server.",
                "docs": "/docs",
            },
        }


harness.attach_app(app)
harness.mount_all_plugin_routers()


if __name__ == "__main__":
    strict_port = os.getenv("HAOYUAN_PORT_STRICT", "").strip().lower() in {"1", "true", "yes", "on"}
    port = SERVER_PORT if strict_port else resolve_free_port(SERVER_HOST, SERVER_PORT)
    update_runtime(api_port=port)
    if port != SERVER_PORT:
        print(f"[HaoYuan] port {SERVER_PORT} is in use, falling back to {port}", flush=True)
    print(f"[HaoYuan] API serving at http://{SERVER_HOST}:{port}", flush=True)
    uvicorn.run(
        "main:app",
        host=SERVER_HOST,
        port=port,
        reload=False,
        timeout_graceful_shutdown=_shutdown_grace_seconds(),
    )
