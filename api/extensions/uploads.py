from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse

from configs.configs import prefix
from core import images as chat_images
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["uploads"])

_IMAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, max-age=86400",
}


@router.post("/uploads/images")
async def upload_image(file: UploadFile = File(...)):
    data = await file.read(chat_images.MAX_IMAGE_BYTES + 1)
    if not data:
        return fail("图片为空", 400)
    if len(data) > chat_images.MAX_IMAGE_BYTES:
        return fail("图片不能超过 8MB", 400)
    try:
        record = chat_images.save_image(data, file.filename or "image", file.content_type or "")
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(record, "已上传")


@router.get("/uploads/images/{image_id}")
async def get_image(image_id: str):
    target = chat_images.resolve_image(image_id)
    if target is None:
        return fail("图片不存在", 404)
    return FileResponse(
        target,
        media_type=chat_images.mime_for_path(target) or "application/octet-stream",
        headers=dict(_IMAGE_HEADERS),
    )
