from __future__ import annotations

"""CPU wake-word / ASR model manager for the Realtime Voice Kit.

Model layout (inside the single project root, `models/`):

models/
  sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/
    encoder-epoch-12-avg-2-chunk-16-left-64.onnx
    decoder-epoch-12-avg-2-chunk-16-left-64.onnx
    joiner-epoch-12-avg-2-chunk-16-left-64.onnx
    tokens.txt
    keywords.txt            # e.g. 你好豪源
  SenseVoiceSmall/
    model.onnx
    tokens.txt

The download URL is documented, verified after extraction and never writes
outside the supplied models directory.
"""

import hashlib
import shutil
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

KWS_DIR_NAME = "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"
KWS_DOWNLOAD_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
    f"{KWS_DIR_NAME}.tar.bz2"
)
KWS_REQUIRED = (
    "encoder-epoch-12-avg-2-chunk-16-left-64.onnx",
    "decoder-epoch-12-avg-2-chunk-16-left-64.onnx",
    "joiner-epoch-12-avg-2-chunk-16-left-64.onnx",
    "tokens.txt",
)
DEFAULT_KEYWORDS = "你好豪源"


def kws_dir(models_dir: str | Path) -> Path:
    return Path(models_dir).expanduser().resolve() / KWS_DIR_NAME


def kws_installed(models_dir: str | Path) -> bool:
    directory = kws_dir(models_dir)
    if not directory.is_dir():
        return False
    for name in KWS_REQUIRED:
        if not (directory / name).is_file() or (directory / name).stat().st_size <= 0:
            return False
    keywords = directory / "keywords.txt"
    if not keywords.is_file():
        return False
    return bool(keywords.read_text(encoding="utf-8", errors="ignore").strip())


def write_keywords(models_dir: str | Path, phrase: str = DEFAULT_KEYWORDS) -> Path:
    directory = kws_dir(models_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "keywords.txt"
    # sherpa-onnx keyword format: phrase [optional :boost] [@display]
    path.write_text(f"{phrase} :2.0 @{phrase}\n", encoding="utf-8")
    return path


def health(models_dir: str | Path) -> dict[str, Any]:
    directory = kws_dir(models_dir)
    installed = kws_installed(models_dir)
    return {
        "kws": {
            "status": "ready" if installed else "disabled",
            "wake_ready": installed,
            "backend": "sherpa-onnx-kws",
            "model_dir": str(directory),
            "missing": [
                name for name in (*KWS_REQUIRED, "keywords.txt")
                if not (directory / name).is_file()
            ],
            "detail": "" if installed else "未安装 KWS 模型，已降级为点击说话",
        }
    }


def download_kws(models_dir: str | Path, url: str = KWS_DOWNLOAD_URL, force: bool = False) -> Path:
    """Download + verify the KWS archive inside `models_dir` (project root only)."""
    root = Path(models_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / KWS_DIR_NAME
    if kws_installed(root) and not force:
        return target
    archive = root / f"{KWS_DIR_NAME}.tar.bz2"
    tmp = root / f".{KWS_DIR_NAME}.download"
    if not archive.is_file() or archive.stat().st_size == 0:
        with urllib.request.urlopen(url, timeout=120) as response, open(tmp, "wb") as handle:
            shutil.copyfileobj(response, handle)
        tmp.replace(archive)
    if archive.suffix == ".bz2" or archive.name.endswith(".tar.bz2"):
        import tarfile

        with tarfile.open(archive, "r:bz2") as bundle:
            for member in bundle.getmembers():
                resolved = (root / member.name).resolve()
                if root not in resolved.parents and resolved != root:
                    raise ValueError("archive entry escapes models directory")
            bundle.extractall(root)
    elif zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                resolved = (root / name).resolve()
                if root not in resolved.parents and resolved != root:
                    raise ValueError("archive entry escapes models directory")
            bundle.extractall(root)
    write_keywords(root)
    if not kws_installed(root):
        raise RuntimeError("KWS model files incomplete after download")
    return target


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()
