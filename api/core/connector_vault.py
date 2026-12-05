from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from pathlib import Path
from typing import Any

from configs.configs import DATA_DIR
from core.connector_contract import NAME_RE

_LOCK = threading.RLock()
_KEY_CACHE: bytes | None = None
_MAGIC = b"HYCV1"


def vault_dir() -> Path:
    path = Path(DATA_DIR) / "connectors"
    path.mkdir(parents=True, exist_ok=True)
    return path


def secrets_dir() -> Path:
    path = vault_dir() / "secrets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _key_path() -> Path:
    return vault_dir() / ".vault_key"


def _chmod(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _root_key() -> bytes:
    global _KEY_CACHE
    if _KEY_CACHE is not None:
        return _KEY_CACHE
    with _LOCK:
        if _KEY_CACHE is not None:
            return _KEY_CACHE
        path = _key_path()
        if path.is_file():
            data = path.read_bytes().strip()
            if data:
                _KEY_CACHE = hashlib.sha256(data).digest()
                return _KEY_CACHE
        raw = os.urandom(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(raw)
        _chmod(temporary)
        temporary.replace(path)
        _chmod(path)
        _KEY_CACHE = hashlib.sha256(raw).digest()
        return _KEY_CACHE


def _derive(root: bytes, nonce: bytes, label: bytes) -> bytes:
    return hmac.new(root, label + nonce, hashlib.sha256).digest()


def _keystream(key: bytes, length: int) -> bytes:
    blocks = bytearray()
    counter = 0
    while len(blocks) < length:
        blocks.extend(hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(blocks[:length])


def _encrypt(plaintext: bytes, root: bytes) -> bytes:
    nonce = os.urandom(16)
    enc_key = _derive(root, nonce, b"enc")
    mac_key = _derive(root, nonce, b"mac")
    stream = _keystream(enc_key, len(plaintext))
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, stream))
    tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    return _MAGIC + nonce + tag + ciphertext


def _decrypt(blob: bytes, root: bytes) -> bytes:
    if not blob.startswith(_MAGIC) or len(blob) < len(_MAGIC) + 48:
        raise ValueError("invalid connector secret file")
    body = blob[len(_MAGIC):]
    nonce, tag, ciphertext = body[:16], body[16:48], body[48:]
    mac_key = _derive(root, nonce, b"mac")
    expected = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("connector secret integrity check failed")
    enc_key = _derive(root, nonce, b"enc")
    stream = _keystream(enc_key, len(ciphertext))
    return bytes(a ^ b for a, b in zip(ciphertext, stream))


def _path(name: str) -> Path:
    if not NAME_RE.match(name or ""):
        raise ValueError(f"invalid connector name: {name!r}")
    return secrets_dir() / f"{name}.enc"


def exists(name: str) -> bool:
    return _path(name).is_file()


def load(name: str) -> dict[str, Any]:
    path = _path(name)
    if not path.is_file():
        return {}
    with _LOCK:
        blob = path.read_bytes()
    if not blob:
        return {}
    try:
        plaintext = _decrypt(blob, _root_key())
        data = json.loads(plaintext.decode("utf-8"))
    except (ValueError, OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save(name: str, data: dict[str, Any]) -> None:
    path = _path(name)
    payload = json.dumps(data or {}, ensure_ascii=False, indent=2).encode("utf-8")
    blob = _encrypt(payload, _root_key())
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(blob)
        _chmod(temporary)
        temporary.replace(path)
        _chmod(path)


def delete(name: str) -> None:
    path = _path(name)
    with _LOCK:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def merge(name: str, values: dict[str, Any]) -> dict[str, Any]:
    data = load(name)
    data.update(values)
    save(name, data)
    return data


def get_value(name: str, key: str, default: Any = None) -> Any:
    return load(name).get(key, default)
