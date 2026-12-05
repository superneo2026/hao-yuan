from __future__ import annotations

import io
import zipfile
from pathlib import Path

from core import updater


def _zip_bytes(include_engine: bool = True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hao-yuan-master/package.json", '{"version": "1.2.3"}')
        if include_engine:
            archive.writestr("hao-yuan-master/api/haoyuan_engine.py", "print('ok')\n")
    return buffer.getvalue()


def test_valid_archive_requires_engine(tmp_path):
    good = tmp_path / "good.zip"
    good.write_bytes(_zip_bytes(True))
    assert updater._valid_archive(good) is True

    no_engine = tmp_path / "no-engine.zip"
    no_engine.write_bytes(_zip_bytes(False))
    assert updater._valid_archive(no_engine) is False

    html = tmp_path / "html.zip"
    html.write_bytes(b"<!doctype html><html>login</html>" * 100)
    assert updater._valid_archive(html) is False


def test_download_archive_falls_back_to_next_source(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "archive_urls", lambda: ["https://bad/archive.zip", "https://good/archive.zip"])

    def fake_download(url: str, target: Path, data_dir: Path) -> None:
        if "bad" in url:
            target.write_bytes(b"<!doctype html><html>not a zip</html>" * 100)
        else:
            target.write_bytes(_zip_bytes(True))

    monkeypatch.setattr(updater, "_http_download", fake_download)
    archive = updater._download_archive_sources(tmp_path)
    assert archive.is_file()
    assert updater._valid_archive(archive) is True


def test_download_archive_reports_when_all_sources_fail(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "archive_urls", lambda: ["https://bad/archive.zip"])

    def fake_download(url: str, target: Path, data_dir: Path) -> None:
        target.write_bytes(b"<html>nope</html>" * 100)

    monkeypatch.setattr(updater, "_http_download", fake_download)
    try:
        updater._download_archive_sources(tmp_path)
    except RuntimeError as exc:
        assert "更新包下载失败" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
