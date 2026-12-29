from __future__ import annotations

import base64
import json
import re
import uuid
from pathlib import Path
from typing import Any

from configs.configs import UPLOADS_DIR

ALLOWED_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES_PER_MESSAGE = 6
IMAGE_ID_RE = re.compile(r"^img_[0-9a-f]{32}\.(?:png|jpg|webp|gif)$")

_EXT_BY_MIME = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}
_MIME_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
}
def images_dir() -> Path:
    folder = Path(UPLOADS_DIR) / "images"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def detect_image_mime(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _clean_name(name: str, ext: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", str(name or "")).strip()
    cleaned = cleaned[:100]
    if not cleaned:
        cleaned = f"image.{ext}"
    if "." not in cleaned:
        cleaned = f"{cleaned}.{ext}"
    return cleaned


def mime_for_path(path: Path) -> str:
    return _MIME_BY_EXT.get(path.suffix.lower().lstrip("."), "")


def save_image(data: bytes, filename: str = "image", content_type: str = "") -> dict[str, Any]:
    if not data:
        raise ValueError("图片为空")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片不能超过 8MB")
    mime = detect_image_mime(data)
    if mime not in ALLOWED_IMAGE_MIMES:
        raise ValueError("仅支持 PNG/JPG/WEBP/GIF 图片")
    ext = _EXT_BY_MIME[mime]
    image_id = f"img_{uuid.uuid4().hex}.{ext}"
    target = images_dir() / image_id
    target.write_bytes(data)
    return {
        "id": image_id,
        "name": _clean_name(filename, ext),
        "mime": mime,
        "size": len(data),
        "url": f"/api/uploads/images/{image_id}",
    }


def resolve_image(image_id: str) -> Path | None:
    value = str(image_id or "").strip()
    if not IMAGE_ID_RE.fullmatch(value):
        return None
    try:
        folder = images_dir().resolve()
        target = (folder / value).resolve()
    except OSError:
        return None
    if target.parent != folder:
        return None
    return target if target.is_file() else None


def normalize_image_ref(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    image_id = str(item.get("id") or "").strip()
    target = resolve_image(image_id)
    if target is None:
        return None
    try:
        size = target.stat().st_size
    except OSError:
        return None
    mime = mime_for_path(target)
    if size <= 0 or size > MAX_IMAGE_BYTES or mime not in ALLOWED_IMAGE_MIMES:
        return None
    ext = _EXT_BY_MIME[mime]
    return {
        "id": image_id,
        "name": _clean_name(str(item.get("name") or ""), ext),
        "mime": mime,
        "size": size,
    }


def normalize_image_refs(items: Any) -> tuple[list[dict[str, Any]], list[str]]:
    out: list[dict[str, Any]] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for item in items or []:
        raw_id = str(item.get("id") or "").strip() if isinstance(item, dict) else str(item or "").strip()
        if not raw_id or raw_id in seen:
            continue
        seen.add(raw_id)
        normalized = normalize_image_ref(item if isinstance(item, dict) else {"id": raw_id})
        if normalized is None:
            invalid.append(raw_id)
            continue
        out.append(normalized)
    return out, invalid


def _image_part(image_id: str) -> dict[str, Any] | None:
    target = resolve_image(image_id)
    if target is None:
        return None
    mime = mime_for_path(target)
    if mime not in ALLOWED_IMAGE_MIMES:
        return None
    try:
        raw = target.read_bytes()
    except OSError:
        return None
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        return None
    data = base64.b64encode(raw).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def image_parts(image_ids: list[str]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for image_id in image_ids or []:
        part = _image_part(image_id)
        if part is not None:
            parts.append(part)
    return parts


def images_from_meta(meta: Any) -> list[str]:
    value = meta
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except (ValueError, TypeError):
            return []
    if not isinstance(value, dict):
        return []
    out: list[str] = []
    for item in value.get("images") or []:
        if isinstance(item, dict):
            image_id = str(item.get("id") or "").strip()
        else:
            image_id = str(item or "").strip()
        if image_id:
            out.append(image_id)
    return out


def build_user_content(
    text: str,
    image_ids: list[str],
    placeholder: str = "请识别并理解我发送的图片。",
) -> str | list[dict[str, Any]]:
    base = str(text or "").strip()
    parts = image_parts(image_ids)
    if not parts:
        return base
    return [{"type": "text", "text": base or placeholder}, *parts]
