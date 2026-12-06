from __future__ import annotations

from tools import dev

from tests.test_tools import ctx_for


def _seed_site(tmp_path, main_py: str, seo: bool):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "main.py").write_text(main_py, encoding="utf-8")
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body><h1>app</h1></body></html>", encoding="utf-8")
    (tmp_path / "index.html").write_text(
        '<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width">'
        "<title>t</title></head><body><nav></nav><h1>app</h1><section>body</section></body></html>",
        encoding="utf-8",
    )
    if seo:
        (dist / "robots.txt").write_text("User-agent: *\n", encoding="utf-8")
        (dist / "sitemap.xml").write_text("<urlset></urlset>", encoding="utf-8")


def test_web_audit_flags_spa_fallback_cors_and_seo(tmp_path):
    main_py = (
        "from fastapi import FastAPI\n"
        "from fastapi.staticfiles import StaticFiles\n"
        "app = FastAPI()\n"
        "app.add_middleware(CORSMiddleware, allow_origins=[\"*\"], allow_credentials=True)\n"
        "app.mount('/', StaticFiles(directory='dist', html=True))\n"
    )
    _seed_site(tmp_path, main_py, seo=False)
    audit = dev.web_audit(ctx_for(tmp_path), {"path": "."})
    assert "deploy checks" in audit
    assert "SPA fallback" in audit
    assert "allow_credentials" in audit
    assert "missing robots.txt" in audit
    assert "missing sitemap.xml" in audit


def test_web_audit_accepts_conformant_fastapi(tmp_path):
    main_py = (
        "from fastapi import FastAPI\n"
        "from fastapi.staticfiles import StaticFiles\n"
        "from starlette.responses import FileResponse\n"
        "class SPAStaticFiles(StaticFiles):\n"
        "    async def get_response(self, path, scope):\n"
        "        return FileResponse('dist/index.html')\n"
        "app = FastAPI()\n"
        "app.add_middleware(CORSMiddleware, allow_origins=[\"https://hao-yuan.net\"])\n"
        "app.mount('/', SPAStaticFiles(directory='dist', html=True))\n"
    )
    _seed_site(tmp_path, main_py, seo=True)
    audit = dev.web_audit(ctx_for(tmp_path), {"path": "."})
    assert "deploy checks" in audit
    assert "looks conformant" in audit
    assert "has no SPA fallback" not in audit
    assert "allow_credentials=True is rejected" not in audit


def test_web_audit_plain_html_has_no_deploy_block(tmp_path):
    (tmp_path / "index.html").write_text(
        '<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width">'
        "<title>t</title></head><body><nav></nav><h1>t</h1><section>x</section></body></html>",
        encoding="utf-8",
    )
    audit = dev.web_audit(ctx_for(tmp_path), {"path": "."})
    assert "deploy checks" not in audit
