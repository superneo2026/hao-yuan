from __future__ import annotations

import asyncio
import codecs
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

try:
    from plugin_api import API_PREFIX, DATA_ROOT
except ImportError:
    from configs.configs import DATA_DIR as DATA_ROOT, prefix as API_PREFIX

PLUGIN_NAME = "remote-desktop"
VERSION = "1.0.1"
ROOT = Path(DATA_ROOT) / "remote-desktop"
STATE_PATH = ROOT / "state.json"
RECORDINGS_DIR = ROOT / "recordings"
UI_DIR = Path(__file__).parent / "ui"

FRAME_MAGIC = b"HYF1"
AUDIO_MAGIC = b"HYA1"
FRAME_HEADER = struct.Struct(">4sHHH")
AUDIO_HEADER = struct.Struct(">4sIHH")

TICKET_TTL = 120.0
MAX_CONTROL_QUEUE = 2000
MAX_FILE_CHUNK = 256 * 1024
DEFAULT_FPS = 12
DEFAULT_QUALITY = 62
GUACD_HOST = os.getenv("HAOYUAN_GUACD_HOST", "127.0.0.1")
GUACD_PORT = int(os.getenv("HAOYUAN_GUACD_PORT", "4822"))
DEFAULT_PORTS = {"rdp": "3389", "vnc": "5900", "ssh": "22"}


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _ensure_dirs() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)


def _empty_state() -> dict[str, Any]:
    return {"hosts": {}, "version": 1}


def _load_state() -> dict[str, Any]:
    _ensure_dirs()
    if not STATE_PATH.is_file():
        return _empty_state()
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_state()
    if not isinstance(data, dict):
        return _empty_state()
    data.setdefault("hosts", {})
    return data


def _save_state(state: dict[str, Any]) -> None:
    _ensure_dirs()
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


_state_lock = asyncio.Lock()


SENSITIVE_TARGET_KEYS = {"password", "private-key", "passphrase", "sftp-password", "sftp-private-key"}


def _public_host(host: dict[str, Any]) -> dict[str, Any]:
    kind = host.get("kind", "agent")
    if kind == "agent":
        online = host.get("id", "") in _agents
    else:
        online = bool(host.get("target")) and _guacd_available()
    target = {
        key: value
        for key, value in (host.get("target") or {}).items()
        if str(key).lower() not in SENSITIVE_TARGET_KEYS
    }
    legacy = bool(host.get("token")) and not host.get("device_id")
    approved = bool(host.get("approved", legacy))
    return {
        "id": host.get("id", ""),
        "device_id": host.get("device_id", "") or (host.get("id", "") if kind == "agent" else ""),
        "name": host.get("name", ""),
        "kind": kind,
        "platform": host.get("platform", "") or (kind.upper() if kind != "agent" else ""),
        "version": host.get("version", ""),
        "monitors": host.get("monitors", []),
        "caps": host.get("caps", {}),
        "desktop": host.get("desktop", {}),
        "online": online,
        "approved": approved,
        "paused": bool(host.get("paused")),
        "legacy": legacy,
        "last_seen": host.get("last_seen", ""),
        "created_at": host.get("created_at", ""),
        "target": target,
    }


def _hash_secret(secret: str) -> str:
    return hashlib.sha256((secret or "").encode("utf-8")).hexdigest()


def _find_host_by_device(state: dict[str, Any], device_id: str) -> dict[str, Any] | None:
    device_id = (device_id or "").strip()
    if not device_id:
        return None
    for host in (state.get("hosts") or {}).values():
        if str(host.get("device_id", "")) == device_id or str(host.get("id", "")) == device_id:
            return host
    return None


def _find_host_by_token(state: dict[str, Any], token: str) -> dict[str, Any] | None:
    token = (token or "").strip()
    if not token:
        return None
    for host in (state.get("hosts") or {}).values():
        if secrets.compare_digest(str(host.get("token", "")), token):
            return host
    return None


class _Sink:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.ctrl: asyncio.Queue[str] = asyncio.Queue(maxsize=MAX_CONTROL_QUEUE)
        self.frame: bytes | None = None
        self.audio: bytes | None = None
        self.event = asyncio.Event()
        self.closed = False

    def send_control(self, payload: dict[str, Any]) -> None:
        if self.closed:
            return
        try:
            self.ctrl.put_nowait(json.dumps(payload, ensure_ascii=False))
        except asyncio.QueueFull:
            try:
                self.ctrl.get_nowait()
                self.ctrl.put_nowait(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass
        self.event.set()

    def send_frame(self, data: bytes) -> None:
        if self.closed:
            return
        self.frame = data
        self.event.set()

    def send_audio(self, data: bytes) -> None:
        if self.closed:
            return
        self.audio = data
        self.event.set()

    def close(self) -> None:
        self.closed = True
        self.event.set()

    async def run(self) -> None:
        while not self.closed:
            await self.event.wait()
            self.event.clear()
            while not self.ctrl.empty() and not self.closed:
                try:
                    text = self.ctrl.get_nowait()
                except asyncio.QueueEmpty:
                    break
                try:
                    await self.ws.send_text(text)
                except Exception:
                    self.close()
                    return
            if self.audio is not None and not self.closed:
                data, self.audio = self.audio, None
                try:
                    await self.ws.send_bytes(data)
                except Exception:
                    self.close()
                    return
            if self.frame is not None and not self.closed:
                data, self.frame = self.frame, None
                try:
                    await self.ws.send_bytes(data)
                except Exception:
                    self.close()
                    return


class _Recorder:
    def __init__(self, host_id: str, host_name: str):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.id = f"{stamp}-{uuid.uuid4().hex[:6]}"
        self.dir = RECORDINGS_DIR / host_id / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.dir / "meta.jsonl"
        self.meta = self.meta_path.open("w", encoding="utf-8")
        self.count = 0
        self.started = time.time()
        (self.dir / "session.json").write_text(
            json.dumps(
                {"id": self.id, "host_id": host_id, "host": host_name, "started_at": _now_iso()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def write(self, data: bytes) -> None:
        if len(data) < FRAME_HEADER.size:
            return
        magic, monitor, width, height = FRAME_HEADER.unpack(data[: FRAME_HEADER.size])
        if magic != FRAME_MAGIC:
            return
        self.count += 1
        name = f"{self.count:06d}.jpg"
        try:
            (self.dir / name).write_bytes(data[FRAME_HEADER.size :])
        except OSError:
            return
        record = {"file": name, "monitor": monitor, "w": width, "h": height, "t": round(time.time() - self.started, 3)}
        try:
            self.meta.write(json.dumps(record, ensure_ascii=False) + "\n")
            self.meta.flush()
        except OSError:
            pass

    def stop(self) -> dict[str, Any]:
        try:
            self.meta.close()
        except OSError:
            pass
        (self.dir / "session.json").write_text(
            json.dumps(
                {
                    "id": self.id,
                    "host_id": self.dir.parent.name,
                    "host": "",
                    "started_at": datetime.fromtimestamp(self.started, tz=timezone.utc).isoformat(),
                    "stopped_at": _now_iso(),
                    "frames": self.count,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return {"id": self.id, "frames": self.count, "dir": str(self.dir)}


class _AgentConn:
    def __init__(self, host_id: str, ws: WebSocket):
        self.host_id = host_id
        self.ws = ws
        self.sink = _Sink(ws)
        self.viewers: set[str] = set()
        self.options: dict[str, Any] = {}
        self.pending_auth: dict[str, asyncio.Future] = {}


class _ViewerConn:
    def __init__(self, host_id: str, ws: WebSocket):
        self.id = uuid.uuid4().hex
        self.host_id = host_id
        self.ws = ws
        self.sink = _Sink(ws)
        self.recorder: _Recorder | None = None


_agents: dict[str, _AgentConn] = {}
_viewers: dict[str, _ViewerConn] = {}
_tickets: dict[str, dict[str, Any]] = {}


def _prune_tickets() -> None:
    now = time.time()
    for key in [k for k, v in _tickets.items() if v.get("expires", 0) < now]:
        _tickets.pop(key, None)


def _issue_ticket(host_id: str, guac: bool = False) -> str:
    _prune_tickets()
    ticket = secrets.token_urlsafe(24)
    _tickets[ticket] = {"host_id": host_id, "expires": time.time() + TICKET_TTL, "guac": bool(guac)}
    return ticket


def _consume_ticket_entry(ticket: str) -> dict[str, Any]:
    _prune_tickets()
    entry = _tickets.pop((ticket or "").strip(), None)
    if not entry or entry.get("expires", 0) < time.time():
        return {}
    return entry


def _consume_ticket(ticket: str) -> str:
    entry = _consume_ticket_entry(ticket)
    if not entry or entry.get("guac"):
        return ""
    return str(entry.get("host_id") or "")


def _broadcast(host_id: str, payload: dict[str, Any]) -> None:
    agent = _agents.get(host_id)
    if not agent:
        return
    for viewer_id in list(agent.viewers):
        viewer = _viewers.get(viewer_id)
        if viewer:
            viewer.sink.send_control(payload)


def _agent_command(request: Request, token: str) -> str:
    base = str(request.base_url).rstrip("/")
    return f"python agent.py --server {base} --token {token}"

async def _request_agent_auth(agent: "_AgentConn", mode: str, password: str, operator: str = "") -> dict:
    request_id = secrets.token_urlsafe(12)
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    agent.pending_auth[request_id] = future
    agent.sink.send_control(
        {
            "t": "auth-request",
            "request_id": request_id,
            "mode": mode,
            "password": password,
            "operator": operator,
        }
    )
    try:
        result = await asyncio.wait_for(future, timeout=8)
        return result or {"ok": False, "reason": "no-response"}
    except asyncio.TimeoutError:
        return {"ok": False, "reason": "timeout"}
    finally:
        agent.pending_auth.pop(request_id, None)


async def _authorize_host(host: dict, mode: str, password: str, operator: str = "") -> dict:
    host_id = str(host.get("id") or "")
    kind = str(host.get("kind") or "agent")
    if kind != "agent":
        if not _guacd_available():
            return {"code": 400, "data": None, "message": "guacd 未运行，无法连接 RDP/VNC/SSH 主机"}
        if not host.get("target"):
            return {"code": 400, "data": None, "message": "该主机缺少连接目标配置"}
        ticket = _issue_ticket(host_id, guac=True)
        return {
            "code": 200,
            "data": {"ticket": ticket, "host_id": host_id, "ws": "/remote-desktop/guac", "kind": kind, "mode": "guac"},
        }
    if host_id not in _agents:
        return {"code": 409, "data": None, "message": "设备当前离线，请先在目标机器启动 Agent"}
    if host.get("paused"):
        return {"code": 423, "data": None, "message": "该设备已暂停接受控制，请先恢复被控"}
    if host.get("secret_hash"):
        if mode == "unattended" and not host.get("approved"):
            return {"code": 403, "data": None, "message": "该设备尚未信任，请先点击“信任”或使用会话密码连接"}
        if mode != "unattended" and not password:
            return {"code": 400, "data": None, "message": "请输入被控端显示的会话密码"}
        result = await _request_agent_auth(_agents[host_id], mode, password, operator)
        if not result.get("ok"):
            reason = str(result.get("reason") or "denied")
            messages = {
                "invalid-password": "会话密码错误",
                "unattended-disabled": "该设备未启用无人值守连接",
                "timeout": "设备未在预期时间内响应",
            }
            return {"code": 403, "data": None, "message": messages.get(reason, "设备拒绝了本次连接")}
    ticket = _issue_ticket(host_id)
    return {
        "code": 200,
        "data": {"ticket": ticket, "host_id": host_id, "ws": "/remote-desktop/ws", "kind": "agent", "mode": mode},
    }



class HostBody(BaseModel):
    name: str = ""
    kind: str = "agent"
    target: dict[str, Any] = {}


class SessionBody(BaseModel):
    host_id: str


class ConnectBody(BaseModel):
    device_id: str = ""
    host_id: str = ""
    password: str = ""
    mode: str = ""


_guacd_cache = {"at": 0.0, "ok": False}


def _guacd_available() -> bool:
    now = time.time()
    if now - _guacd_cache["at"] < 5.0:
        return bool(_guacd_cache["ok"])
    ok = False
    try:
        with socket.create_connection((GUACD_HOST, GUACD_PORT), timeout=0.4):
            ok = True
    except OSError:
        ok = False
    _guacd_cache.update({"at": now, "ok": ok})
    return ok


def _parse_instruction(text: str) -> list[str]:
    elements: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        dot = text.find(".", index)
        if dot < 0:
            break
        try:
            count = int(text[index:dot])
        except ValueError:
            break
        start = dot + 1
        end = start + count
        elements.append(text[start:end])
        index = end + 1
    return elements


def _encode_instruction(elements: list[Any]) -> str:
    parts = [f"{len(str(item))}.{item}" for item in elements]
    return ",".join(parts) + ";"


def _guac_params(host: dict[str, Any]) -> dict[str, str]:
    kind = str(host.get("kind") or "rdp")
    target = host.get("target") or {}
    params: dict[str, str] = {
        "protocol": kind,
        "hostname": str(target.get("hostname") or ""),
        "port": str(target.get("port") or DEFAULT_PORTS.get(kind, "")),
        "username": str(target.get("username") or ""),
        "password": str(target.get("password") or ""),
        "domain": str(target.get("domain") or ""),
        "security": str(target.get("security") or "any"),
        "ignore-cert": "true",
        "width": str(target.get("width") or 1280),
        "height": str(target.get("height") or 720),
        "dpi": str(target.get("dpi") or 96),
        "resize-method": str(target.get("resize-method") or "display-update"),
        "enable-drive": "true",
        "drive-name": "HaoYuan",
        "create-drive-path": "true",
        "enable-audio": "true",
        "read-only": "false",
        "clipboard-encoding": "UTF-8",
        "color-depth": str(target.get("color-depth") or 24),
        "cursor": "local",
        "swap-red-blue": "false",
        "destructive": "false",
        "disable-auth": "false",
    }
    for key, value in target.items():
        name = str(key)
        if name in params or isinstance(value, (dict, list)):
            continue
        if isinstance(value, bool):
            params[name] = "true" if value else "false"
        elif isinstance(value, (int, float, str)):
            params[name] = str(value)
    return params


router_api = APIRouter(prefix=API_PREFIX, tags=[PLUGIN_NAME])
router_ws = APIRouter(tags=[PLUGIN_NAME])


@router_api.get("/remote-desktop/overview")
async def overview(request: Request):
    state = _load_state()
    hosts = [_public_host(host) for host in (state.get("hosts") or {}).values()]
    hosts.sort(key=lambda item: (not item["online"], item["name"].lower()))
    return {
        "code": 200,
        "data": {
            "instance": {
                "hostname": socket.gethostname(),
                "version": VERSION,
                "guacd": _guacd_available(),
                "server": str(request.base_url).rstrip("/"),
            },
            "hosts": hosts,
            "recordings": _list_recordings_raw(),
        },
    }


@router_api.get("/remote-desktop/hosts")
async def list_hosts():
    state = _load_state()
    return {"code": 200, "data": [_public_host(host) for host in (state.get("hosts") or {}).values()]}


@router_api.post("/remote-desktop/hosts")
async def create_host(body: HostBody, request: Request):
    name = (body.name or "").strip()[:80] or f"主机-{secrets.token_hex(2)}"
    kind = (body.kind or "agent").strip().lower()
    if kind not in {"agent", "rdp", "vnc", "ssh"}:
        kind = "agent"
    target = {
        str(key): value
        for key, value in (body.target or {}).items()
        if isinstance(value, (str, int, float, bool))
    }
    host_id = uuid.uuid4().hex[:12]
    token = secrets.token_urlsafe(24)
    host = {
        "id": host_id,
        "name": name,
        "kind": kind,
        "token": token,
        "created_at": _now_iso(),
        "last_seen": "",
        "platform": "",
        "version": "",
        "monitors": [],
        "caps": {},
        "target": target,
    }
    async with _state_lock:
        state = _load_state()
        state["hosts"][host_id] = host
        _save_state(state)
    public = _public_host(host)
    public["agent_command"] = _agent_command(request, token) if kind == "agent" else ""
    if kind == "agent":
        public["token"] = token
    return {"code": 200, "data": public}


@router_api.delete("/remote-desktop/hosts/{host_id}")
async def delete_host(host_id: str):
    async with _state_lock:
        state = _load_state()
        existed = (state.get("hosts") or {}).pop(host_id, None)
        if existed is not None:
            _save_state(state)
    agent = _agents.get(host_id)
    if agent:
        agent.sink.send_control({"t": "shutdown"})
    return {"code": 200, "data": {"id": host_id, "deleted": existed is not None}}


@router_api.post("/remote-desktop/hosts/{host_id}/rotate")
async def rotate_host(host_id: str, request: Request):
    async with _state_lock:
        state = _load_state()
        host = (state.get("hosts") or {}).get(host_id)
        if not host:
            return {"code": 404, "data": None, "message": "host not found"}
        host["token"] = secrets.token_urlsafe(24)
        _save_state(state)
    agent = _agents.get(host_id)
    if agent:
        agent.sink.send_control({"t": "shutdown"})
    public = _public_host(host)
    public["agent_command"] = _agent_command(request, host["token"]) if host.get("kind", "agent") == "agent" else ""
    return {"code": 200, "data": public}


@router_api.post("/remote-desktop/session")
async def create_session(body: SessionBody):
    host_id = (body.host_id or "").strip()
    state = _load_state()
    host = (state.get("hosts") or {}).get(host_id)
    if not host:
        return {"code": 404, "data": None, "message": "host not found"}
    if str(host.get("kind", "agent")) != "agent":
        return await _authorize_host(host, "guac", "", "")
    if not host.get("secret_hash"):
        return await _authorize_host(host, "legacy", "", "")
    mode = "unattended" if host.get("approved") else "adhoc"
    return await _authorize_host(host, mode, "", "session")


@router_api.post("/remote-desktop/connect")
async def connect_device(body: ConnectBody, request: Request):
    state = _load_state()
    target = (body.device_id or body.host_id or "").strip()
    host = _find_host_by_device(state, target)
    if not host:
        return {"code": 404, "data": None, "message": "未找到该设备 ID"}
    mode = (body.mode or "").strip().lower()
    if mode not in {"adhoc", "unattended"}:
        mode = "unattended" if host.get("approved") else "adhoc"
    operator = request.client.host if request.client else ""
    return await _authorize_host(host, mode, body.password or "", operator)


async def _set_paused(device_id: str, paused: bool) -> dict:
    async with _state_lock:
        state = _load_state()
        host = _find_host_by_device(state, device_id)
        if not host:
            return {"code": 404, "data": None, "message": "device not found"}
        host["paused"] = bool(paused)
        _save_state(state)
    agent = _agents.get(str(host.get("id") or ""))
    if agent is not None:
        agent.sink.send_control({"t": "control-pause" if paused else "control-resume"})
        if paused:
            for viewer_id in list(agent.viewers):
                viewer = _viewers.get(viewer_id)
                if viewer:
                    viewer.sink.send_control({"t": "error", "message": "被控端已暂停接受控制"})
                    await asyncio.sleep(0.08)
                    try:
                        await viewer.ws.close(code=4001)
                    except Exception:
                        pass
    return {"code": 200, "data": _public_host(host)}


@router_api.post("/remote-desktop/devices/{device_id}/pause")
async def pause_device(device_id: str):
    return await _set_paused(device_id, True)


@router_api.post("/remote-desktop/devices/{device_id}/resume")
async def resume_device(device_id: str):
    return await _set_paused(device_id, False)


@router_api.post("/remote-desktop/devices/{device_id}/approve")
async def approve_device(device_id: str):
    async with _state_lock:
        state = _load_state()
        host = _find_host_by_device(state, device_id)
        if not host:
            return {"code": 404, "data": None, "message": "device not found"}
        host["approved"] = True
        _save_state(state)
    return {"code": 200, "data": _public_host(host)}


def _list_recordings_raw() -> list[dict[str, Any]]:
    if not RECORDINGS_DIR.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for host_dir in RECORDINGS_DIR.iterdir():
        if not host_dir.is_dir():
            continue
        for session_dir in host_dir.iterdir():
            if not session_dir.is_dir():
                continue
            meta = {}
            session_file = session_dir / "session.json"
            if session_file.is_file():
                try:
                    meta = json.loads(session_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    meta = {}
            frames = sum(1 for _ in session_dir.glob("*.jpg"))
            size = sum(p.stat().st_size for p in session_dir.glob("*.jpg") if p.is_file())
            items.append(
                {
                    "id": session_dir.name,
                    "host_id": host_dir.name,
                    "host": meta.get("host", ""),
                    "started_at": meta.get("started_at", ""),
                    "stopped_at": meta.get("stopped_at", ""),
                    "frames": frames,
                    "size": size,
                    "dir": str(session_dir),
                }
            )
    items.sort(key=lambda item: item["started_at"], reverse=True)
    return items


@router_api.get("/remote-desktop/recordings")
async def list_recordings():
    return {"code": 200, "data": _list_recordings_raw()}


@router_api.delete("/remote-desktop/recordings/{recording_id}")
async def delete_recording(recording_id: str):
    if not RECORDINGS_DIR.is_dir():
        return {"code": 404, "data": None, "message": "recording not found"}
    for host_dir in RECORDINGS_DIR.iterdir():
        target = host_dir / recording_id
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            return {"code": 200, "data": {"id": recording_id, "deleted": True}}
    return {"code": 404, "data": None, "message": "recording not found"}


@router_api.get("/remote-desktop/recordings/{recording_id}/download")
async def download_recording(recording_id: str):
    if not RECORDINGS_DIR.is_dir():
        return JSONResponse(status_code=404, content={"code": 404, "data": None, "message": "recording not found"})
    for host_dir in RECORDINGS_DIR.iterdir():
        target = host_dir / recording_id
        if not target.is_dir():
            continue
        handle, tmp_name = tempfile.mkstemp(suffix=".zip")
        os.close(handle)
        with zipfile.ZipFile(tmp_name, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(target.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(target).as_posix())
        return FileResponse(tmp_name, filename=f"{recording_id}.zip", media_type="application/zip")
    return JSONResponse(status_code=404, content={"code": 404, "data": None, "message": "recording not found"})


def _save_host_update(host_id: str, patch: dict[str, Any]) -> None:
    state = _load_state()
    host = (state.get("hosts") or {}).get(host_id)
    if not host:
        return
    host.update(patch)
    _save_state(state)


async def _register_agent(host_id: str, ws: WebSocket) -> "_AgentConn":
    previous = _agents.get(host_id)
    if previous:
        previous.sink.close()
        try:
            await previous.ws.close(code=4000)
        except Exception:
            pass
    agent = _AgentConn(host_id, ws)
    _agents[host_id] = agent
    _save_host_update(host_id, {"last_seen": _now_iso()})
    return agent


async def _agent_receive_loop(agent: "_AgentConn", host_id: str) -> None:
    sender = asyncio.create_task(agent.sink.run())
    try:
        while True:
            message = await agent.ws.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                data = message["bytes"]
                if len(data) < 4:
                    continue
                magic = data[:4]
                for viewer_id in list(agent.viewers):
                    viewer = _viewers.get(viewer_id)
                    if not viewer:
                        continue
                    if magic == FRAME_MAGIC:
                        viewer.sink.send_frame(data)
                        if viewer.recorder is not None:
                            viewer.recorder.write(data)
                    elif magic == AUDIO_MAGIC:
                        viewer.sink.send_audio(data)
                continue
            text = message.get("text")
            if not text:
                continue
            try:
                payload = json.loads(text)
            except ValueError:
                continue
            kind = payload.get("t")
            if kind == "auth-result":
                future = agent.pending_auth.pop(str(payload.get("request_id") or ""), None)
                if future is not None and not future.done():
                    future.set_result(payload)
                continue
            if kind == "hello":
                patch = {
                    "platform": str(payload.get("platform") or ""),
                    "version": str(payload.get("version") or ""),
                    "monitors": payload.get("monitors") or [],
                    "caps": payload.get("caps") or {},
                    "desktop": payload.get("desktop") or {},
                    "last_seen": _now_iso(),
                }
                if payload.get("name"):
                    patch["name"] = str(payload["name"])[:80]
                _save_host_update(host_id, patch)
                _broadcast(host_id, {"t": "host", **patch})
            elif kind == "input-ack":
                _broadcast(host_id, payload)
            else:
                _broadcast(host_id, payload)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        agent.sink.close()
        sender.cancel()
        try:
            await sender
        except BaseException:
            pass
        for future in list(agent.pending_auth.values()):
            if not future.done():
                future.set_result({"ok": False, "reason": "agent-disconnected"})
        agent.pending_auth.clear()
        if _agents.get(host_id) is agent:
            _agents.pop(host_id, None)
        for viewer_id in list(agent.viewers):
            viewer = _viewers.get(viewer_id)
            if viewer:
                viewer.sink.send_control({"t": "offline"})
        _save_host_update(host_id, {"last_seen": _now_iso()})


@router_ws.websocket("/remote-desktop/agent")
async def agent_endpoint(ws: WebSocket):
    await ws.accept()
    token = (ws.query_params.get("token") or "").strip()
    if token:
        state = _load_state()
        host = _find_host_by_token(state, token)
        if not host:
            await ws.send_text(json.dumps({"t": "error", "message": "invalid token"}))
            await ws.close(code=4401)
            return
        if not host.get("approved"):
            host["approved"] = True
            _save_state(state)
        host_id = host["id"]
        agent = await _register_agent(host_id, ws)
        agent.sink.send_control({"t": "welcome", "host_id": host_id, "version": VERSION})
        await _agent_receive_loop(agent, host_id)
        return

    try:
        message = await asyncio.wait_for(ws.receive(), timeout=10)
    except Exception:
        await ws.close(code=4408)
        return
    text = message.get("text") if isinstance(message, dict) else None
    if not text:
        await ws.close(code=4401)
        return
    try:
        payload = json.loads(text)
    except ValueError:
        await ws.close(code=4401)
        return
    if payload.get("t") != "auth":
        await ws.send_text(json.dumps({"t": "auth-error", "reason": "auth-required", "message": "auth required"}))
        await ws.close(code=4401)
        return
    device_id = str(payload.get("device_id") or "").strip()
    secret = str(payload.get("device_secret") or "")
    legacy_token = str(payload.get("legacy_token") or "").strip()
    if not device_id or not secret:
        await ws.send_text(json.dumps({"t": "auth-error", "reason": "invalid-request", "message": "missing device identity"}))
        await ws.close(code=4401)
        return
    secret_hash = _hash_secret(secret)
    rejection = ""
    host = None
    async with _state_lock:
        state = _load_state()
        host = _find_host_by_device(state, device_id)
        if host is None and legacy_token:
            migrated = _find_host_by_token(state, legacy_token)
            if migrated:
                migrated["device_id"] = device_id
                migrated["secret_hash"] = secret_hash
                migrated["approved"] = True
                migrated["token"] = ""
                migrated["kind"] = "agent"
                host = migrated
        if host is not None:
            stored = str(host.get("secret_hash") or "")
            if stored and not secrets.compare_digest(stored, secret_hash):
                rejection = "设备密钥不匹配"
                host = None
            elif not stored:
                if legacy_token and secrets.compare_digest(str(host.get("token") or ""), legacy_token):
                    host["secret_hash"] = secret_hash
                    host["token"] = ""
                    host["approved"] = True
                    host["device_id"] = device_id
                else:
                    rejection = "设备尚未登记"
                    host = None
        if host is None and not rejection:
            existing = (state.get("hosts") or {}).get(device_id)
            if existing is not None:
                stored = str(existing.get("secret_hash") or "")
                if stored and not secrets.compare_digest(stored, secret_hash):
                    rejection = "设备 ID 冲突"
                else:
                    host = existing
            else:
                host = {
                    "id": device_id,
                    "device_id": device_id,
                    "name": str(payload.get("name") or "")[:80] or f"设备-{device_id[-4:]}",
                    "kind": "agent",
                    "token": "",
                    "secret_hash": secret_hash,
                    "approved": False,
                    "created_at": _now_iso(),
                    "last_seen": _now_iso(),
                    "platform": "",
                    "version": "",
                    "monitors": [],
                    "caps": {},
                    "desktop": {},
                    "target": {},
                }
                state.setdefault("hosts", {})[device_id] = host
        if host is not None:
            host.update(
                {
                    "platform": str(payload.get("platform") or ""),
                    "version": str(payload.get("version") or ""),
                    "monitors": payload.get("monitors") or [],
                    "caps": payload.get("caps") or {},
                    "desktop": payload.get("desktop") or {},
                    "paused": bool(host.get("paused")) or bool(payload.get("paused")),
                    "last_seen": _now_iso(),
                }
            )
            if payload.get("name"):
                host["name"] = str(payload["name"])[:80]
            _save_state(state)
    if rejection or host is None:
        await ws.send_text(json.dumps({"t": "auth-error", "reason": "rejected", "message": rejection or "device rejected"}))
        await ws.close(code=4401)
        return
    host_id = host["id"]
    agent = await _register_agent(host_id, ws)
    agent.sink.send_control(
        {"t": "auth-ok", "device_id": device_id, "approved": bool(host.get("approved")), "host_id": host_id}
    )
    await _agent_receive_loop(agent, host_id)


@router_ws.websocket("/remote-desktop/ws")
async def viewer_endpoint(ws: WebSocket):
    await ws.accept()
    ticket = (ws.query_params.get("ticket") or "").strip()
    host_id = _consume_ticket(ticket)
    if not host_id:
        await ws.send_text(json.dumps({"t": "error", "message": "invalid or expired ticket"}))
        await ws.close(code=4401)
        return
    agent = _agents.get(host_id)
    if not agent:
        await ws.send_text(json.dumps({"t": "error", "message": "host is offline"}))
        await ws.close(code=1011)
        return
    viewer = _ViewerConn(host_id, ws)
    _viewers[viewer.id] = viewer
    agent.viewers.add(viewer.id)
    state = _load_state()
    host = (state.get("hosts") or {}).get(host_id, {})
    viewer.sink.send_control(
        {
            "t": "hello",
            "host": {"id": host_id, "name": host.get("name", ""), "platform": host.get("platform", "")},
            "monitors": host.get("monitors", []),
            "caps": host.get("caps", {}),
            "desktop": host.get("desktop", {}),
        }
    )
    if not agent.options:
        agent.options = {"monitor": 1, "fps": DEFAULT_FPS, "quality": DEFAULT_QUALITY, "audio": False}
        agent.sink.send_control({"t": "start", **agent.options})
    sender = asyncio.create_task(viewer.sink.run())
    try:
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                break
            text = message.get("text")
            if not text:
                continue
            try:
                payload = json.loads(text)
            except ValueError:
                continue
            kind = payload.get("t")
            if kind == "record":
                action = payload.get("action")
                if action == "start" and viewer.recorder is None:
                    viewer.recorder = _Recorder(host_id, host.get("name", ""))
                    viewer.sink.send_control({"t": "recording", "active": True, "id": viewer.recorder.id})
                elif action == "stop" and viewer.recorder is not None:
                    result = viewer.recorder.stop()
                    viewer.recorder = None
                    viewer.sink.send_control({"t": "recording", "active": False, **result})
                continue
            if kind == "quality":
                agent.options.update(
                    {
                        "fps": int(payload.get("fps") or agent.options.get("fps", DEFAULT_FPS)),
                        "quality": int(payload.get("quality") or agent.options.get("quality", DEFAULT_QUALITY)),
                    }
                )
            elif kind == "monitor":
                agent.options["monitor"] = int(payload.get("id") or 1)
            elif kind == "audio":
                agent.options["audio"] = bool(payload.get("enabled"))
            agent.sink.send_control(payload)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        viewer.sink.close()
        sender.cancel()
        try:
            await sender
        except BaseException:
            pass
        if viewer.recorder is not None:
            try:
                viewer.recorder.stop()
            except Exception:
                pass
            viewer.recorder = None
        agent.viewers.discard(viewer.id)
        _viewers.pop(viewer.id, None)
        if not agent.viewers:
            agent.options = {}
            agent.sink.send_control({"t": "stop"})


@router_ws.websocket("/remote-desktop/guac")
async def guac_endpoint(ws: WebSocket):
    protocols = ws.scope.get("subprotocols") or []
    await ws.accept(subprotocol="guacamole" if "guacamole" in protocols else None)
    entry = _consume_ticket_entry((ws.query_params.get("ticket") or "").strip())
    if not entry or not entry.get("guac"):
        await ws.send_text(json.dumps({"t": "error", "message": "invalid or expired ticket"}))
        await ws.close(code=4401)
        return
    host_id = str(entry.get("host_id") or "")
    state = _load_state()
    host = (state.get("hosts") or {}).get(host_id)
    if not host or str(host.get("kind", "agent")) == "agent":
        await ws.close(code=4404)
        return
    if not _guacd_available():
        await ws.send_text(json.dumps({"t": "error", "message": "guacd is not running"}))
        await ws.close(code=1011)
        return
    try:
        reader, writer = await asyncio.open_connection(GUACD_HOST, GUACD_PORT)
    except OSError as exc:
        await ws.send_text(json.dumps({"t": "error", "message": f"guacd connection failed: {exc}"}))
        await ws.close(code=1011)
        return
    tasks: list[asyncio.Task] = []
    try:
        kind = str(host.get("kind") or "rdp")
        params = _guac_params(host)
        writer.write(_encode_instruction(["select", kind]).encode("utf-8"))
        await writer.drain()
        buffer = b""
        while b";" not in buffer:
            chunk = await asyncio.wait_for(reader.read(8192), timeout=10)
            if not chunk:
                raise ConnectionError("guacd closed during handshake")
            buffer += chunk
        head, _, rest = buffer.partition(b";")
        elements = _parse_instruction(head.decode("utf-8", "replace"))
        version = elements[1] if len(elements) > 1 else ""
        arg_names = elements[2:] if elements and elements[0] == "args" else []
        values = [version] + [params.get(name, "") for name in arg_names]
        writer.write(_encode_instruction(["size", params.get("width", "1280"), params.get("height", "720"), params.get("dpi", "96")]).encode("utf-8"))
        writer.write(_encode_instruction(["audio", "audio/L16"]).encode("utf-8"))
        writer.write(_encode_instruction(["image", "image/png", "image/jpeg"]).encode("utf-8"))
        writer.write(_encode_instruction(["video"]).encode("utf-8"))
        writer.write(_encode_instruction(["connect"] + values).encode("utf-8"))
        await writer.drain()
        if rest:
            await ws.send_text(rest.decode("utf-8", "replace"))
        decoder = codecs.getincrementaldecoder("utf-8")("replace")

        async def tcp_to_ws() -> None:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                text = decoder.decode(chunk)
                if text:
                    await ws.send_text(text)

        async def ws_to_tcp() -> None:
            async for message in ws.iter_text():
                elements = _parse_instruction(message.rstrip(";"))
                if elements and elements[0] == "":
                    if len(elements) >= 3 and elements[1] == "ping":
                        await ws.send_text(_encode_instruction(["", "ping", elements[2]]))
                    continue
                writer.write(message.encode("utf-8"))
                await writer.drain()

        tasks = [asyncio.create_task(tcp_to_ws()), asyncio.create_task(ws_to_tcp())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in pending:
            try:
                await task
            except BaseException:
                pass
        for task in done:
            try:
                task.result()
            except BaseException:
                pass
    except Exception:
        pass
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
        try:
            await ws.close()
        except Exception:
            pass


@router_ws.get("/remote-desktop/agent.py")
async def download_agent():
    path = Path(__file__).parent / "agent.py"
    return FileResponse(path, media_type="text/x-python", filename="agent.py", headers={"Cache-Control": "no-cache"})


@router_ws.get("/remote-desktop/requirements-agent.txt")
async def download_requirements():
    path = Path(__file__).parent / "requirements-agent.txt"
    if not path.is_file():
        return JSONResponse(status_code=404, content={"code": 404, "data": None, "message": "not found"})
    return FileResponse(path, media_type="text/plain", filename="requirements-agent.txt", headers={"Cache-Control": "no-cache"})


@router_ws.get("/remote-desktop/ui")
@router_ws.get("/remote-desktop/ui/")
async def ui_index():
    return FileResponse(
        UI_DIR / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
    )


@router_ws.get("/remote-desktop/ui/{asset:path}")
async def ui_asset(asset: str):
    target = (UI_DIR / asset).resolve()
    try:
        target.relative_to(UI_DIR.resolve())
    except ValueError:
        return JSONResponse(status_code=404, content={"code": 404, "message": "not found"})
    if not target.is_file():
        return JSONResponse(status_code=404, content={"code": 404, "message": "not found"})
    return FileResponse(
        target,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
    )


async def startup(ctx) -> None:
    _ensure_dirs()


async def shutdown(ctx) -> None:
    for agent in list(_agents.values()):
        agent.sink.close()
        try:
            await agent.ws.close(code=1001)
        except Exception:
            pass
    for viewer in list(_viewers.values()):
        viewer.sink.close()
        try:
            await viewer.ws.close(code=1001)
        except Exception:
            pass
    _agents.clear()
    _viewers.clear()
    _tickets.clear()


def register(ctx) -> None:
    ctx.add_router(router_api)
    ctx.add_router(router_ws)
