from __future__ import annotations

import asyncio
import codecs
import hashlib
import importlib.util
import json
import os
import platform
import secrets
import shutil
import socket
import ssl
import struct
import sys
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

try:
    from plugin_api import API_PREFIX, DATA_ROOT
except ImportError:
    from configs.configs import DATA_DIR as DATA_ROOT, prefix as API_PREFIX

PLUGIN_NAME = "remote-desktop"
VERSION = "1.1.0"
ROOT = Path(DATA_ROOT) / "remote-desktop"
STATE_PATH = ROOT / "state.json"
NODE_CONFIG_PATH = ROOT / "node.json"
NODE_IDENTITY_PATH = ROOT / "node-identity.json"
REMOTES_CONFIG_PATH = ROOT / "remotes.json"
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
_relay_tickets: dict[str, dict[str, Any]] = {}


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



def _load_json_file(path: Path, default: Any) -> Any:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data


def _save_json_file(path: Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)


def _new_session_password() -> str:
    return "".join(secrets.choice("23456789") for _ in range(8))


def _self_controller_url() -> str:
    try:
        from configs.configs import SERVER_HOST, SERVER_PORT
        from configs.runtime import runtime_port

        port = runtime_port("api_port", SERVER_PORT)
        host = SERVER_HOST or "127.0.0.1"
        if host in {"0.0.0.0", "::", ""}:
            host = "127.0.0.1"
        return f"http://{host}:{port}"
    except Exception:
        return ""


def _default_node_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "name": socket.gethostname(),
        "controllers": [],
        "self_register": False,
        "root": os.path.expanduser("~"),
        "session_password": _new_session_password(),
        "allow_unattended": True,
        "paused": False,
        "fps": DEFAULT_FPS,
        "quality": DEFAULT_QUALITY,
        "scale": 1.0,
        "insecure": False,
        "synthetic": False,
    }


def _normalize_controllers(value: Any) -> list[str]:
    if isinstance(value, str):
        items = value.replace(",", "\n").splitlines()
    elif isinstance(value, (list, tuple)):
        items = [str(item) for item in value]
    else:
        items = []
    urls: list[str] = []
    for item in items:
        url = str(item or "").strip().rstrip("/")
        if url and url not in urls:
            urls.append(url)
    return urls


def _node_config() -> dict[str, Any]:
    cfg = _default_node_config()
    saved = _load_json_file(NODE_CONFIG_PATH, {})
    if isinstance(saved, dict):
        for key in cfg:
            if key in saved:
                cfg[key] = saved[key]
    cfg["controllers"] = _normalize_controllers(cfg.get("controllers"))
    cfg["fps"] = max(1, min(30, int(cfg.get("fps") or DEFAULT_FPS)))
    cfg["quality"] = max(20, min(90, int(cfg.get("quality") or DEFAULT_QUALITY)))
    try:
        cfg["scale"] = max(0.2, min(1.0, float(cfg.get("scale") or 1.0)))
    except (TypeError, ValueError):
        cfg["scale"] = 1.0
    if not str(cfg.get("session_password") or ""):
        cfg["session_password"] = _new_session_password()
    return cfg


def _save_node_config(cfg: dict[str, Any]) -> None:
    _save_json_file(NODE_CONFIG_PATH, cfg)


def _effective_controllers(cfg: dict[str, Any]) -> list[str]:
    urls = _normalize_controllers(cfg.get("controllers"))
    if cfg.get("self_register"):
        self_url = _self_controller_url()
        if self_url and self_url not in urls:
            urls.insert(0, self_url)
    return urls


_agent_module = None


def _agent_mod():
    global _agent_module
    if _agent_module is None:
        path = Path(__file__).parent / "agent.py"
        spec = importlib.util.spec_from_file_location("haoyuan_remote_desktop_agent", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules["haoyuan_remote_desktop_agent"] = module
        spec.loader.exec_module(module)
        _agent_module = module
    return _agent_module


def _node_identity() -> dict[str, Any]:
    try:
        return _agent_mod()._load_identity(str(NODE_IDENTITY_PATH))
    except Exception:
        data = _load_json_file(NODE_IDENTITY_PATH, {})
        return data if isinstance(data, dict) else {}


def _build_agent_args(cfg: dict[str, Any], controller_url: str):
    mod = _agent_mod()
    parser = mod.build_parser()
    argv = [
        "--server",
        controller_url,
        "--name",
        str(cfg.get("name") or socket.gethostname()),
        "--root",
        str(cfg.get("root") or os.path.expanduser("~")),
        "--state",
        str(NODE_IDENTITY_PATH),
        "--password",
        str(cfg.get("session_password") or _new_session_password()),
        "--no-rotate",
        "--fps",
        str(int(cfg.get("fps") or DEFAULT_FPS)),
        "--quality",
        str(int(cfg.get("quality") or DEFAULT_QUALITY)),
        "--scale",
        str(float(cfg.get("scale") or 1.0)),
    ]
    if not cfg.get("allow_unattended", True):
        argv.append("--no-unattended")
    if cfg.get("insecure"):
        argv.append("--insecure")
    if cfg.get("synthetic"):
        argv.append("--synthetic")
    return parser.parse_args(argv)


_node_runtime: dict[str, Any] = {"sessions": [], "error": ""}


async def _node_agent_loop(agent: Any, controller_url: str) -> None:
    try:
        await agent.run()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[remote-desktop:node] {controller_url} stopped: {exc}", flush=True)


async def _stop_node_runtime() -> None:
    sessions = list(_node_runtime.get("sessions") or [])
    _node_runtime["sessions"] = []
    for session in sessions:
        task = session.get("task")
        if task is not None and not task.done():
            task.cancel()
    for session in sessions:
        task = session.get("task")
        if task is not None:
            try:
                await task
            except BaseException:
                pass


async def _start_node_runtime() -> dict[str, Any]:
    await _stop_node_runtime()
    _node_runtime["error"] = ""
    cfg = _node_config()
    if not cfg.get("enabled"):
        return _node_status()
    controllers = _effective_controllers(cfg)
    if not controllers:
        _node_runtime["error"] = "未配置控制端地址"
        return _node_status()
    _node_identity()
    sessions: list[dict[str, Any]] = []
    errors: list[str] = []
    for url in controllers:
        try:
            agent = _agent_mod().Agent(_build_agent_args(cfg, url))
            agent.paused = bool(cfg.get("paused"))
            task = asyncio.create_task(_node_agent_loop(agent, url))
            sessions.append({"controller": url, "agent": agent, "task": task})
        except Exception as exc:
            errors.append(f"{url}: {exc}")
    _node_runtime["sessions"] = sessions
    if errors:
        _node_runtime["error"] = "; ".join(errors)[:400]
    return _node_status()


def _node_status() -> dict[str, Any]:
    cfg = _node_config()
    identity = _node_identity()
    connections = []
    paused_states = []
    for session in _node_runtime.get("sessions") or []:
        agent = session.get("agent")
        if agent is None:
            continue
        paused_states.append(bool(getattr(agent, "paused", False)))
        connections.append(
            {
                "controller": session.get("controller", ""),
                "connected": bool(getattr(agent, "authenticated", False) and getattr(agent, "ws", None) is not None),
                "status": str(getattr(agent, "status", "") or ""),
                "paused": bool(getattr(agent, "paused", False)),
                "desktop": getattr(agent, "desktop", {}) or {},
                "caps": getattr(agent, "caps", {}) or {},
                "monitors": agent.monitor_list() if hasattr(agent, "monitor_list") else [],
            }
        )
    if paused_states:
        cfg["paused"] = any(paused_states)
    return {
        "config": cfg,
        "device_id": str(identity.get("device_id") or ""),
        "session_password": str(cfg.get("session_password") or ""),
        "running": bool(connections),
        "connections": connections,
        "error": _node_runtime.get("error", ""),
    }


def _set_node_paused(paused: bool) -> None:
    cfg = _node_config()
    cfg["paused"] = bool(paused)
    _save_node_config(cfg)
    for session in _node_runtime.get("sessions") or []:
        agent = session.get("agent")
        if agent is None:
            continue
        agent.paused = bool(paused)
        try:
            agent._set_status("已暂停接受控制" if paused else "已恢复接受控制")
        except Exception:
            pass
        if getattr(agent, "ws", None) is not None and getattr(agent, "authenticated", False):
            try:
                asyncio.create_task(agent._send_json({"t": "state", "paused": bool(paused)}))
            except Exception:
                pass


def _normalize_remote_url(value: Any) -> str:
    url = str(value or "").strip().rstrip("/")
    if not url:
        return ""
    if not url.startswith(("http://", "https://", "ws://", "wss://")):
        url = "https://" + url
    if url.startswith("ws://"):
        url = "http://" + url[5:]
    elif url.startswith("wss://"):
        url = "https://" + url[6:]
    return url.rstrip("/")


def _load_remotes() -> list[dict[str, Any]]:
    data = _load_json_file(REMOTES_CONFIG_PATH, {})
    remotes = data.get("remotes") if isinstance(data, dict) else None
    if not isinstance(remotes, list):
        return []
    out = []
    for item in remotes:
        if not isinstance(item, dict):
            continue
        url = _normalize_remote_url(item.get("url"))
        if not url:
            continue
        out.append(
            {
                "id": str(item.get("id") or uuid.uuid4().hex[:8]),
                "name": str(item.get("name") or url)[:80],
                "url": url,
                "token": str(item.get("token") or ""),
                "insecure": bool(item.get("insecure")),
            }
        )
    return out


def _save_remotes(remotes: list[dict[str, Any]]) -> None:
    _save_json_file(REMOTES_CONFIG_PATH, {"remotes": remotes})


def _public_remote(remote: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": remote.get("id", ""),
        "name": remote.get("name", ""),
        "url": remote.get("url", ""),
        "has_token": bool(remote.get("token")),
        "insecure": bool(remote.get("insecure")),
    }


def _remote_headers(remote: dict[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {}
    if remote.get("token"):
        headers["Authorization"] = f"Bearer {remote['token']}"
    return headers


async def _fetch_remote_overview(remote: dict[str, Any]) -> dict[str, Any]:
    url = str(remote.get("url") or "").rstrip("/") + "/api/remote-desktop/overview"
    async with httpx.AsyncClient(timeout=6.0, verify=not remote.get("insecure")) as client:
        response = await client.get(url, headers=_remote_headers(remote))
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("invalid response")
    if payload.get("code") not in (None, 200):
        raise ValueError(str(payload.get("message") or "remote error"))
    return payload.get("data") or {}


def _prune_relay_tickets() -> None:
    now = time.time()
    for key in [k for k, v in _relay_tickets.items() if v.get("expires", 0) < now]:
        _relay_tickets.pop(key, None)


def _issue_relay_ticket(remote: dict[str, Any], info: dict[str, Any]) -> str:
    _prune_relay_tickets()
    ticket = secrets.token_urlsafe(24)
    _relay_tickets[ticket] = {
        "remote": remote,
        "remote_ticket": str(info.get("ticket") or ""),
        "remote_ws": str(info.get("ws") or "/remote-desktop/ws"),
        "expires": time.time() + TICKET_TTL,
    }
    return ticket


async def _bridge_sockets(ws: WebSocket, remote_ws: Any) -> None:
    async def browser_to_remote() -> None:
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                return
            if message.get("text") is not None:
                await remote_ws.send(message["text"])
            elif message.get("bytes") is not None:
                await remote_ws.send(message["bytes"])

    async def remote_to_browser() -> None:
        while True:
            data = await remote_ws.recv()
            if isinstance(data, bytes):
                await ws.send_bytes(data)
            else:
                await ws.send_text(data)

    tasks = [asyncio.create_task(browser_to_remote()), asyncio.create_task(remote_to_browser())]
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


class NodeBody(BaseModel):
    enabled: bool | None = None
    name: str | None = None
    controllers: Any = None
    self_register: bool | None = None
    root: str | None = None
    session_password: str | None = None
    allow_unattended: bool | None = None
    paused: bool | None = None
    fps: int | None = None
    quality: int | None = None
    scale: float | None = None
    insecure: bool | None = None
    synthetic: bool | None = None


class RemoteBody(BaseModel):
    name: str = ""
    url: str = ""
    token: str = ""
    insecure: bool = False


class RemoteConnectBody(BaseModel):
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


@router_api.get("/remote-desktop/node")
async def get_node():
    return {"code": 200, "data": _node_status()}


@router_api.post("/remote-desktop/node")
async def set_node(body: NodeBody):
    cfg = _node_config()
    patch = body.model_dump(exclude_none=True)
    if "controllers" in patch:
        patch["controllers"] = _normalize_controllers(patch["controllers"])
    for key, value in patch.items():
        if key in cfg:
            cfg[key] = value
    if not str(cfg.get("session_password") or ""):
        cfg["session_password"] = _new_session_password()
    _save_node_config(cfg)
    status = await _start_node_runtime()
    return {"code": 200, "data": status, "message": "被控节点配置已应用"}


@router_api.post("/remote-desktop/node/pause")
async def pause_node():
    _set_node_paused(True)
    return {"code": 200, "data": _node_status()}


@router_api.post("/remote-desktop/node/resume")
async def resume_node():
    _set_node_paused(False)
    return {"code": 200, "data": _node_status()}


@router_api.post("/remote-desktop/node/rotate")
async def rotate_node_password():
    cfg = _node_config()
    cfg["session_password"] = _new_session_password()
    _save_node_config(cfg)
    status = await _start_node_runtime()
    return {"code": 200, "data": status}


@router_api.get("/remote-desktop/remotes")
async def list_remotes():
    remotes = _load_remotes()

    async def enrich(remote: dict[str, Any]) -> dict[str, Any]:
        entry = _public_remote(remote)
        try:
            data = await _fetch_remote_overview(remote)
            entry["online"] = True
            entry["instance"] = data.get("instance") or {}
            entry["hosts"] = data.get("hosts") or []
        except Exception as exc:
            entry["online"] = False
            entry["error"] = str(exc)[:200]
            entry["hosts"] = []
        return entry

    results = await asyncio.gather(*(enrich(item) for item in remotes)) if remotes else []
    return {"code": 200, "data": results}


@router_api.post("/remote-desktop/remotes")
async def add_remote(body: RemoteBody):
    url = _normalize_remote_url(body.url)
    if not url:
        return {"code": 400, "data": None, "message": "请填写远程控制端地址"}
    remotes = _load_remotes()
    remote = {
        "id": uuid.uuid4().hex[:8],
        "name": (body.name or url).strip()[:80],
        "url": url,
        "token": body.token or "",
        "insecure": bool(body.insecure),
    }
    remotes.append(remote)
    _save_remotes(remotes)
    return {"code": 200, "data": _public_remote(remote)}


@router_api.delete("/remote-desktop/remotes/{remote_id}")
async def delete_remote(remote_id: str):
    remotes = _load_remotes()
    kept = [item for item in remotes if item.get("id") != remote_id]
    _save_remotes(kept)
    return {"code": 200, "data": {"id": remote_id, "deleted": len(kept) != len(remotes)}}


@router_api.post("/remote-desktop/remotes/{remote_id}/connect")
async def connect_remote(remote_id: str, body: RemoteConnectBody):
    remote = next((item for item in _load_remotes() if item.get("id") == remote_id), None)
    if remote is None:
        return {"code": 404, "data": None, "message": "远程控制端不存在"}
    url = remote["url"].rstrip("/") + "/api/remote-desktop/connect"
    payload = {
        "device_id": body.device_id,
        "host_id": body.host_id,
        "password": body.password,
        "mode": body.mode,
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, verify=not remote.get("insecure")) as client:
            response = await client.post(url, json=payload, headers=_remote_headers(remote))
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        return {"code": 502, "data": None, "message": f"连接远程控制端失败：{exc}"}
    if not isinstance(data, dict):
        return {"code": 502, "data": None, "message": "远程控制端返回无效数据"}
    if data.get("code") not in (None, 200):
        return data
    info = data.get("data") or {}
    if str(info.get("kind") or "agent") != "agent":
        return {"code": 400, "data": None, "message": "中继暂仅支持豪源被控节点，不支持 RDP/VNC/SSH"}
    ticket = _issue_relay_ticket(remote, info)
    return {
        "code": 200,
        "data": {
            "ticket": ticket,
            "ws": "/remote-desktop/relay",
            "host_id": info.get("host_id", ""),
            "kind": "agent",
            "mode": info.get("mode", ""),
        },
    }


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
            elif kind == "state":
                patch: dict[str, Any] = {}
                if "paused" in payload:
                    patch["paused"] = bool(payload.get("paused"))
                if patch:
                    _save_host_update(host_id, patch)
                    _broadcast(host_id, {"t": "host", **patch})
                else:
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


@router_ws.websocket("/remote-desktop/relay")
async def relay_endpoint(ws: WebSocket):
    await ws.accept()
    ticket = (ws.query_params.get("ticket") or "").strip()
    entry = _relay_tickets.pop(ticket, None)
    if not entry or entry.get("expires", 0) < time.time():
        await ws.send_text(json.dumps({"t": "error", "message": "relay ticket invalid or expired"}))
        await ws.close(code=4401)
        return
    remote = entry.get("remote") or {}
    parsed = urlsplit(str(remote.get("url") or ""))
    scheme = "wss" if parsed.scheme in {"https", "wss"} else "ws"
    path = str(entry.get("remote_ws") or "/remote-desktop/ws")
    query = f"ticket={quote(str(entry.get('remote_ticket') or ''))}"
    remote_url = f"{scheme}://{parsed.netloc}{path}?{query}"
    kwargs: dict[str, Any] = {"max_size": 32 * 1024 * 1024, "ping_interval": 20, "ping_timeout": 20}
    if scheme == "wss" and remote.get("insecure"):
        kwargs["ssl"] = ssl._create_unverified_context()
    try:
        import websockets

        async with websockets.connect(remote_url, **kwargs) as remote_ws:
            await _bridge_sockets(ws, remote_ws)
    except Exception as exc:
        try:
            await ws.send_text(json.dumps({"t": "error", "message": f"relay failed: {exc}"}))
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass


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


async def _bootstrap_node() -> None:
    await asyncio.sleep(1.0)
    try:
        await _start_node_runtime()
    except Exception as exc:
        print(f"[remote-desktop:node] startup failed: {exc}", flush=True)


async def startup(ctx) -> None:
    _ensure_dirs()
    if not NODE_CONFIG_PATH.is_file():
        _save_node_config(_node_config())
    if _node_config().get("enabled"):
        asyncio.create_task(_bootstrap_node())


async def shutdown(ctx) -> None:
    try:
        await _stop_node_runtime()
    except Exception:
        pass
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
    _relay_tickets.clear()


def register(ctx) -> None:
    ctx.add_router(router_api)
    ctx.add_router(router_ws)
