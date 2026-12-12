from __future__ import annotations

import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

import main


def _origin(client: TestClient, path: str) -> str:
    return str(client.base_url).rstrip("/")


def test_robots_txt_is_served_and_points_at_sitemap(client):
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert "User-agent: *" in body
    assert "Disallow: /api/" in body
    assert f"Sitemap: {_origin(client, '/robots.txt')}/sitemap.xml" in body
    assert body.endswith("\n")


def test_sitemap_xml_is_valid_and_lists_site_root(client):
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert "xml" in response.headers["content-type"]
    root = ET.fromstring(response.text)
    assert root.tag == "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset"
    locs = [node.text for node in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert locs == [f"{_origin(client, '/sitemap.xml')}/"]


def test_public_base_url_strips_control_characters():
    class _Request:
        base_url = "http://example.test/\r\nInjected: 1/"

    assert main._public_base_url(_Request()) == "http://example.test/Injected: 1"
