from __future__ import annotations

import argparse
import asyncio
import base64
import getpass
import io
import json
import math
import os
import platform
import secrets
import shutil
import struct
import subprocess
import time
from urllib.parse import quote, urlparse

try:
    import fcntl
    import pty
    import termios
except ImportError:
    fcntl = None
    pty = None
    termios = None

try:
    import winpty
except ImportError:
    winpty = None

try:
    import websockets
except ImportError:
    websockets = None

FRAME_MAGIC = b"HYF1"
AUDIO_MAGIC = b"HYA1"
FRAME_HEADER = struct.Struct(">4sHHH")
AUDIO_HEADER = struct.Struct(">4sIHH")
AGENT_VERSION = "1.0.0"
MAX_MESSAGE = 32 * 1024 * 1024
FILE_CHUNK = 256 * 1024
AUDIO_RATE = 16000


def _log(message: str) -> None:
    print(f"[remote-desktop-agent] {message}", flush=True)


def _safe_join(root: str, relative: str) -> str:
    root_real = os.path.realpath(root)
    cleaned = (relative or "").strip().lstrip("/\\")
    target = os.path.realpath(os.path.join(root_real, cleaned))
    if target != root_real and not target.startswith(root_real + os.sep):
        raise ValueError("path escapes the agent root")
    return target


def _parse_size(value: str, fallback: tuple[int, int]) -> tuple[int, int]:
    try:
        w, h = value.lower().split("x", 1)
        return max(64, int(w)), max(64, int(h))
    except Exception:
        return fallback

def _state_path(override: str = "") -> str:
    if override:
        return os.path.realpath(os.path.expanduser(override))
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "HaoYuan", "remote-desktop-agent.json")
    if platform.system() == "Darwin":
        return os.path.expanduser("~/Library/Application Support/HaoYuan/remote-desktop-agent.json")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "hao-yuan", "remote-desktop-agent.json")


def _new_device_id() -> str:
    return "HY-" + secrets.token_hex(5).upper()


def _new_session_password() -> str:
    return "".join(secrets.choice("23456789") for _ in range(8))


def _write_private(path: str, content: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)


def _load_identity(path: str, reset: bool = False) -> dict:
    if not reset and os.path.isfile(path):
        try:
            data = json.loads(open(path, encoding="utf-8").read())
            if isinstance(data, dict) and data.get("device_id") and data.get("device_secret"):
                return data
        except Exception:
            pass
    data = {
        "device_id": _new_device_id(),
        "device_secret": secrets.token_urlsafe(32),
        "created_at": time.time(),
    }
    _write_private(path, json.dumps(data, ensure_ascii=False, indent=2))
    return data



class Agent:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.name = args.name or platform.node()
        self.root = os.path.realpath(os.path.expanduser(args.root))
        self.state_path = _state_path(getattr(args, "state", ""))
        self.identity = _load_identity(self.state_path, bool(getattr(args, "reset_id", False)))
        self.device_id = str(self.identity.get("device_id") or _new_device_id())
        self.device_secret = str(self.identity.get("device_secret") or secrets.token_urlsafe(32))
        self.session_password = args.password or _new_session_password()
        self.authenticated = False
        self.paused = bool(self.identity.get("paused", False))
        self.status = "已暂停接受控制" if self.paused else "等待连接"
        self.synthetic = args.synthetic
        self.scale = max(0.2, min(1.0, args.scale))
        self.fps = max(1, min(30, args.fps))
        self.quality = max(20, min(90, args.quality))
        self.selected = 1
        self.streaming = False
        self.audio_enabled = False
        self.ws = None
        self.loop = None
        self.frame_w = 0
        self.frame_h = 0
        self.last_input = {"text": "", "x": 0, "y": 0, "ts": 0.0}
        self.clipboard_text = ""
        self._clipboard_sent = ""
        self._upload = None
        self._upload_path = ""
        self._capture_task = None
        self._audio_task = None
        self._clipboard_task = None
        self._monitors: list[dict] = []
        self._sct = None
        self._mouse = None
        self._keyboard = None
        self._clipboard_mod = None
        self._audio_queue: asyncio.Queue | None = None
        self._audio_stream = None
        self._terms: dict[str, dict] = {}
        self._sysinfo_task = None
        self.monitor_running = False
        self._capture_error = ""
        self._cpu_prev = None
        self.desktop: dict = {}
        self.caps = {
            "input": False,
            "clipboard": False,
            "files": True,
            "audio": False,
            "multi_monitor": False,
            "screen": False,
            "terminal": False,
            "monitor": True,
        }
        self._synthetic_base: dict[int, object] = {}
        self._init_backends()
        self.desktop = self._detect_desktop()
        self.caps["screen"] = self.desktop.get("mode") in {"desktop", "demo"}
        self.caps["synthetic"] = self.desktop.get("mode") == "demo"
        self.caps["terminal"] = bool(pty is not None or winpty is not None)
        self.caps["monitor"] = True
        self._print_identity()

    def _init_backends(self) -> None:
        if self.synthetic:
            count = max(1, min(4, self.args.synthetic_monitors))
            presets = [(1280, 720), (1024, 768), (1440, 900), (800, 600)]
            for index in range(count):
                width, height = presets[index % len(presets)]
                self._monitors.append(
                    {
                        "id": index + 1,
                        "name": f"虚拟显示器 {index + 1}",
                        "w": width,
                        "h": height,
                        "x": 0,
                        "y": 0,
                        "left": 0,
                        "top": 0,
                        "region_w": width,
                        "region_h": height,
                    }
                )
            self.caps.update({"input": True, "clipboard": True, "files": True, "audio": True, "multi_monitor": count > 1})
            self._build_synthetic_base()
            return
        try:
            import mss

            self._sct = mss.mss()
            raw = list(self._sct.monitors)
            for index, monitor in enumerate(raw[1:], start=1):
                self._monitors.append(
                    {
                        "id": index,
                        "name": f"显示器 {index}",
                        "w": monitor["width"],
                        "h": monitor["height"],
                        "x": monitor["left"],
                        "y": monitor["top"],
                        "left": monitor["left"],
                        "top": monitor["top"],
                        "region_w": monitor["width"],
                        "region_h": monitor["height"],
                    }
                )
            if not self._monitors and raw:
                monitor = raw[0]
                self._monitors.append(
                    {
                        "id": 1,
                        "name": "显示器 1",
                        "w": monitor["width"],
                        "h": monitor["height"],
                        "x": monitor["left"],
                        "y": monitor["top"],
                        "left": monitor["left"],
                        "top": monitor["top"],
                        "region_w": monitor["width"],
                        "region_h": monitor["height"],
                    }
                )
            self.caps["multi_monitor"] = len(self._monitors) > 1
        except Exception as exc:
            _log(f"screen capture unavailable ({exc})")
            self._capture_error = str(exc)
            self._sct = None
            self._monitors = []
        try:
            from pynput.mouse import Controller as MouseController
            from pynput.keyboard import Controller as KeyboardController

            self._mouse = MouseController()
            self._keyboard = KeyboardController()
            self.caps["input"] = True
        except Exception as exc:
            _log(f"input injection unavailable ({exc})")
        try:
            import pyperclip

            self._clipboard_mod = pyperclip
            self.caps["clipboard"] = True
        except Exception:
            pass
        try:
            import sounddevice  # noqa: F401

            self.caps["audio"] = True
        except Exception:
            pass

    def _persist_paused(self) -> None:
        self.identity["paused"] = bool(self.paused)
        try:
            _write_private(self.state_path, json.dumps(self.identity, ensure_ascii=False, indent=2))
        except Exception:
            pass

    def _info_path(self) -> str:
        return os.path.splitext(self.state_path)[0] + ".txt"

    def _info_text(self) -> str:
        return (
            f"Device ID: {self.device_id}\n"
            f"Session password: {self.session_password}\n"
            f"Controller: {self.args.server}\n"
            f"Mode: {(self.desktop or {}).get('mode', 'unknown')}\n"
            f"Paused: {'yes' if self.paused else 'no'}\n"
            f"Status: {self.status}\n"
        )

    def _write_info(self) -> None:
        try:
            _write_private(self._info_path(), self._info_text())
        except Exception:
            pass

    def _print_identity(self) -> None:
        for line in self._info_text().strip().splitlines():
            _log(line)
        self._write_info()

    def _set_status(self, text: str) -> None:
        self.status = text
        _log(f"[status] {text}")
        self._write_info()

    def _console_user(self) -> str:
        try:
            if platform.system() == "Darwin":
                return subprocess.check_output(["stat", "-f%Su", "/dev/console"], text=True, timeout=2).strip()
            if os.name == "nt":
                return os.environ.get("USERNAME", "")
            return getpass.getuser()
        except Exception:
            return os.environ.get("USER", "")

    def _detect_desktop(self) -> dict:
        info = {
            "mode": "headless",
            "reason": "no-display",
            "session": "",
            "console_user": self._console_user(),
            "capture_error": self._capture_error,
        }
        if self.synthetic:
            info.update({"mode": "demo", "reason": "synthetic", "session": "virtual"})
            return info
        if self._monitors and self._sct is not None:
            info.update(
                {
                    "mode": "desktop",
                    "reason": "",
                    "session": os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY") or "console",
                }
            )
            return info
        system = platform.system()
        if system == "Linux":
            if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
                info.update({"mode": "wayland-unsupported", "reason": "wayland-display-detected"})
            elif os.environ.get("DISPLAY"):
                info.update({"mode": "no-permission", "reason": "capture-failed"})
            else:
                info.update({"mode": "headless", "reason": "no-display"})
        elif system == "Darwin":
            user = info["console_user"]
            if user and user not in {"root", "_mbsetupuser", "loginwindow"}:
                info.update({"mode": "no-permission", "reason": "screen-recording-permission"})
            else:
                info.update({"mode": "headless", "reason": "no-gui-session"})
        elif system == "Windows":
            info.update({"mode": "headless", "reason": "no-active-desktop-session"})
        return info

    def _build_synthetic_base(self) -> None:
        from PIL import Image, ImageDraw

        for monitor in self._monitors:
            width = int(monitor["w"] * self.scale)
            height = int(monitor["h"] * self.scale)
            image = Image.new("RGB", (width, height), (12, 18, 32))
            draw = ImageDraw.Draw(image)
            for y in range(height):
                shade = int(12 + 26 * (y / max(1, height)))
                draw.line([(0, y), (width, y)], fill=(shade, shade + 6, shade + 22))
            step = 40
            for x in range(0, width, step):
                draw.line([(x, 0), (x, height)], fill=(26, 34, 54))
            for y in range(0, height, step):
                draw.line([(0, y), (width, y)], fill=(26, 34, 54))
            self._synthetic_base[monitor["id"]] = image

    def monitor_list(self) -> list[dict]:
        return [
            {"id": m["id"], "name": m["name"], "w": m["w"], "h": m["h"], "x": m["x"], "y": m["y"]}
            for m in self._monitors
        ]

    def _current_monitor(self) -> dict | None:
        for monitor in self._monitors:
            if monitor["id"] == self.selected:
                return monitor
        return self._monitors[0] if self._monitors else None

    def _synthetic_frame(self) -> bytes:
        from PIL import ImageDraw

        monitor = self._current_monitor()
        base = self._synthetic_base.get(monitor["id"])
        if base is None:
            self._build_synthetic_base()
            base = self._synthetic_base[monitor["id"]]
        image = base.copy()
        draw = ImageDraw.Draw(image)
        width, height = image.size
        now = time.time()
        cx = int(width / 2 + (width / 2 - 80) * 0.85 * math.sin(now * 0.8))
        cy = int(height / 2 + (height / 2 - 80) * 0.85 * math.cos(now * 1.1))
        radius = 46
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=(96, 220, 255))
        draw.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(18, 24, 40))
        draw.text((24, 22), f"HaoYuan Remote - {self.name}", fill=(230, 238, 255))
        draw.text((24, 48), f"{platform.system()} {platform.release()}  |  {monitor['name']}", fill=(150, 168, 200))
        draw.text((24, 74), time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), fill=(150, 168, 200))
        draw.text((24, 100), f"frame {width}x{height}  fps~{self.fps}  q={self.quality}", fill=(120, 140, 180))
        if self.last_input.get("text"):
            draw.text((24, height - 42), f"last input: {self.last_input['text']}", fill=(255, 210, 120))
        if self.last_input.get("ts"):
            px = int(self.last_input.get("x", 0))
            py = int(self.last_input.get("y", 0))
            if 0 <= px < width and 0 <= py < height:
                draw.line([(px - 14, py), (px + 14, py)], fill=(255, 96, 96), width=2)
                draw.line([(px, py - 14), (px, py + 14)], fill=(255, 96, 96), width=2)
        draw.rectangle([0, 0, width - 1, height - 1], outline=(70, 90, 130))
        out = io.BytesIO()
        image.convert("RGB").save(out, format="JPEG", quality=self.quality)
        header = FRAME_HEADER.pack(FRAME_MAGIC, monitor["id"], width, height)
        self.frame_w, self.frame_h = width, height
        return header + out.getvalue()

    def _real_frame(self) -> bytes:
        from PIL import Image

        monitor = self._current_monitor()
        region = {
            "left": monitor["left"],
            "top": monitor["top"],
            "width": monitor["region_w"],
            "height": monitor["region_h"],
        }
        shot = self._sct.grab(region)
        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        width = max(64, int(image.width * self.scale))
        height = max(64, int(image.height * self.scale))
        if (width, height) != image.size:
            image = image.resize((width, height))
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=self.quality)
        header = FRAME_HEADER.pack(FRAME_MAGIC, monitor["id"], width, height)
        self.frame_w, self.frame_h = width, height
        return header + out.getvalue()

    def _grab(self) -> bytes:
        if self.synthetic:
            return self._synthetic_frame()
        return self._real_frame()

    async def _send_json(self, payload: dict) -> None:
        if self.ws is None:
            return
        try:
            await self.ws.send(json.dumps(payload, ensure_ascii=False))
        except Exception:
            pass

    async def _capture_loop(self) -> None:
        loop = asyncio.get_running_loop()
        interval = 1.0 / max(1, self.fps)
        while self.streaming and self.ws is not None:
            started = time.monotonic()
            try:
                data = await loop.run_in_executor(None, self._grab)
                if self.ws is not None and self.streaming:
                    await self.ws.send(data)
            except Exception as exc:
                _log(f"capture failed: {exc}")
                await asyncio.sleep(0.5)
                continue
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(0.004, interval - elapsed))

    async def _audio_loop(self) -> None:
        if self.synthetic:
            import math

            chunk_frames = int(AUDIO_RATE * 0.02)
            counter = 0
            while self.audio_enabled and self.ws is not None:
                pcm = bytearray()
                for i in range(chunk_frames):
                    sample = int(6000 * math.sin(2 * math.pi * 440 * (counter * chunk_frames + i) / AUDIO_RATE))
                    pcm += struct.pack("<h", sample)
                counter += 1
                header = AUDIO_HEADER.pack(AUDIO_MAGIC, AUDIO_RATE, 1, 16)
                try:
                    await self.ws.send(header + bytes(pcm))
                except Exception:
                    break
                await asyncio.sleep(0.02)
            return
        if self._audio_queue is None:
            return
        while self.audio_enabled and self.ws is not None:
            try:
                pcm = await asyncio.wait_for(self._audio_queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            header = AUDIO_HEADER.pack(AUDIO_MAGIC, AUDIO_RATE, 1, 16)
            try:
                await self.ws.send(header + pcm)
            except Exception:
                break

    def _start_audio(self) -> None:
        if not self.caps.get("audio") or self._audio_task is not None:
            return
        if not self.synthetic:
            try:
                import sounddevice as sd

                loop = asyncio.get_running_loop()
                self._audio_queue = asyncio.Queue(maxsize=64)

                def callback(indata, frames, time_info, status):
                    try:
                        loop.call_soon_threadsafe(self._audio_queue.put_nowait, bytes(indata))
                    except Exception:
                        pass

                self._audio_stream = sd.InputStream(
                    samplerate=AUDIO_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=320,
                    callback=callback,
                    device=self.args.audio_device or None,
                )
                self._audio_stream.start()
            except Exception as exc:
                _log(f"audio capture failed: {exc}")
                self.caps["audio"] = False
                return
        self._audio_task = asyncio.create_task(self._audio_loop())

    def _stop_audio(self) -> None:
        if self._audio_task is not None:
            self._audio_task.cancel()
            self._audio_task = None
        if self._audio_stream is not None:
            try:
                self._audio_stream.stop()
                self._audio_stream.close()
            except Exception:
                pass
            self._audio_stream = None

    async def _clipboard_loop(self) -> None:
        while self.ws is not None:
            try:
                if self._clipboard_mod is not None:
                    text = self._clipboard_mod.paste() or ""
                    if text and text != self._clipboard_sent:
                        self._clipboard_sent = text
                        self.clipboard_text = text
                        await self._send_json({"t": "clipboard", "text": text})
            except Exception:
                pass
            await asyncio.sleep(0.8)

    def _shell_command(self):
        if os.name == "nt":
            return os.environ.get("COMSPEC") or "cmd.exe"
        return os.environ.get("SHELL") or "/bin/bash"

    async def _term_open(self, tid: str, cols: int, rows: int, cwd: str) -> None:
        tid = str(tid or "")
        if not tid or tid in self._terms:
            return
        cols = max(20, min(500, int(cols or 100)))
        rows = max(5, min(200, int(rows or 30)))
        workdir = self.root
        if cwd:
            try:
                candidate = _safe_join(self.root, cwd)
                if os.path.isdir(candidate):
                    workdir = candidate
            except ValueError:
                workdir = self.root
        try:
            if os.name == "nt":
                if winpty is None:
                    raise RuntimeError("Windows terminal requires pywinpty: pip install pywinpty")
                proc = winpty.PtyProcess.spawn(self._shell_command(), cwd=workdir, dimensions=(rows, cols))
                self._terms[tid] = {"proc": proc, "cols": cols, "rows": rows}
                asyncio.create_task(self._term_winpty_reader(tid))
            else:
                if pty is None:
                    raise RuntimeError("terminal requires POSIX pty support")
                master, slave = pty.openpty()
                env = dict(os.environ)
                env.update({"TERM": "xterm-256color", "COLORTERM": "truecolor"})
                proc = subprocess.Popen(
                    [self._shell_command()],
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    cwd=workdir,
                    env=env,
                    preexec_fn=os.setsid,
                    close_fds=True,
                )
                os.close(slave)
                os.set_blocking(master, False)
                self._terms[tid] = {"master": master, "proc": proc, "cols": cols, "rows": rows}
                self._term_resize(tid, cols, rows)
                self.loop.add_reader(master, self._term_readable, tid)
            await self._send_json({"t": "term-opened", "id": tid, "cwd": workdir})
        except Exception as exc:
            _log(f"terminal open failed: {exc}")
            await self._send_json({"t": "term-error", "id": tid, "message": str(exc)})

    def _term_readable(self, tid: str) -> None:
        term = self._terms.get(tid)
        if not term or "master" not in term:
            return
        try:
            data = os.read(term["master"], 65536)
        except BlockingIOError:
            return
        except OSError:
            self._term_close(tid)
            return
        if not data:
            self._term_close(tid)
            return
        asyncio.create_task(
            self._send_json({"t": "term-data", "id": tid, "data": base64.b64encode(data).decode("ascii")})
        )

    async def _term_winpty_reader(self, tid: str) -> None:
        term = self._terms.get(tid)
        if not term:
            return
        proc = term.get("proc")
        try:
            while proc is not None and proc.isalive():
                try:
                    data = await asyncio.to_thread(proc.read, 4096)
                except Exception:
                    break
                if not data:
                    break
                await self._send_json(
                    {"t": "term-data", "id": tid, "data": base64.b64encode(data).decode("ascii")}
                )
        finally:
            self._term_close(tid, notify=True)

    def _term_write(self, tid: str, data: bytes) -> None:
        term = self._terms.get(tid)
        if not term:
            return
        try:
            if os.name == "nt":
                term["proc"].write(data)
            else:
                os.write(term["master"], data)
        except Exception:
            self._term_close(tid)

    def _term_resize(self, tid: str, cols: int, rows: int) -> None:
        term = self._terms.get(tid)
        if not term:
            return
        cols = max(20, min(500, int(cols or 100)))
        rows = max(5, min(200, int(rows or 30)))
        term["cols"], term["rows"] = cols, rows
        try:
            if os.name == "nt":
                term["proc"].setwinsize(rows, cols)
            elif fcntl is not None and termios is not None:
                fcntl.ioctl(term["master"], termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except Exception:
            pass

    def _term_close(self, tid: str, notify: bool = False) -> None:
        term = self._terms.pop(tid, None)
        if not term:
            return
        if "master" in term:
            try:
                if self.loop is not None:
                    self.loop.remove_reader(term["master"])
            except Exception:
                pass
            try:
                os.close(term["master"])
            except Exception:
                pass
        proc = term.get("proc")
        if proc is not None:
            try:
                if os.name == "nt":
                    proc.terminate()
                else:
                    proc.terminate()
            except Exception:
                pass
        if notify:
            asyncio.create_task(self._send_json({"t": "term-exit", "id": tid}))

    def _close_terms(self) -> None:
        for tid in list(self._terms.keys()):
            self._term_close(tid, notify=False)
        self._terms.clear()

    def _collect_sysinfo(self) -> dict:
        data = {
            "host": platform.node(),
            "platform": f"{platform.system()} {platform.release()}",
            "uptime": 0,
            "load": [],
            "cpu": 0,
            "cores": os.cpu_count() or 1,
            "mem": {},
            "swap": {},
            "disk": {},
            "net": {},
            "processes": [],
            "time": time.time(),
        }
        try:
            import psutil

            data["uptime"] = max(0, time.time() - psutil.boot_time())
            data["load"] = list(os.getloadavg()) if hasattr(os, "getloadavg") else []
            data["cpu"] = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            data["mem"] = {"total": mem.total, "used": mem.used, "percent": mem.percent}
            swap = psutil.swap_memory()
            data["swap"] = {"total": swap.total, "used": swap.used, "percent": swap.percent}
            try:
                du = psutil.disk_usage(self.root if os.path.isdir(self.root) else "/")
                data["disk"] = {"total": du.total, "used": du.used, "percent": du.percent, "path": self.root}
            except Exception:
                data["disk"] = {}
            try:
                net = psutil.net_io_counters()
                data["net"] = {"sent": net.bytes_sent, "recv": net.bytes_recv}
            except Exception:
                data["net"] = {}
            processes = []
            for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
                info = proc.info
                processes.append(
                    {
                        "pid": info.get("pid"),
                        "name": info.get("name") or "",
                        "cpu": round(float(info.get("cpu_percent") or 0), 1),
                        "mem": round(float(info.get("memory_percent") or 0), 1),
                    }
                )
            processes.sort(key=lambda item: (item["cpu"], item["mem"]), reverse=True)
            data["processes"] = processes[:12]
            return data
        except Exception:
            pass
        try:
            with open("/proc/uptime") as handle:
                data["uptime"] = float(handle.read().split()[0])
            data["load"] = list(os.getloadavg()) if hasattr(os, "getloadavg") else []
            cpu_total = 0
            try:
                with open("/proc/stat") as handle:
                    fields = handle.readline().split()[1:]
                values = [int(item) for item in fields]
                cpu_idle = values[3] + (values[4] if len(values) > 4 else 0)
                cpu_total = sum(values[:8])
                if self._cpu_prev:
                    total_delta = cpu_total - self._cpu_prev[0]
                    idle_delta = cpu_idle - self._cpu_prev[1]
                    if total_delta > 0:
                        data["cpu"] = round(max(0.0, min(100.0, (total_delta - idle_delta) / total_delta * 100)), 1)
                self._cpu_prev = (cpu_total, cpu_idle)
            except Exception:
                cpu_total = 0
            meminfo = {}
            for line in open("/proc/meminfo"):
                key, _, rest = line.partition(":")
                meminfo[key] = int(rest.strip().split()[0]) * 1024
            total = meminfo.get("MemTotal", 0)
            available = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
            used = max(0, total - available)
            data["mem"] = {"total": total, "used": used, "percent": round(used / total * 100, 1) if total else 0}
            swap_total = meminfo.get("SwapTotal", 0)
            swap_free = meminfo.get("SwapFree", 0)
            data["swap"] = {
                "total": swap_total,
                "used": max(0, swap_total - swap_free),
                "percent": round((swap_total - swap_free) / swap_total * 100, 1) if swap_total else 0,
            }
            du = shutil.disk_usage(self.root if os.path.isdir(self.root) else "/")
            data["disk"] = {"total": du.total, "used": du.used, "percent": round(du.used / du.total * 100, 1), "path": self.root}
            net = {"sent": 0, "recv": 0}
            for line in open("/proc/net/dev"):
                if ":" not in line:
                    continue
                name, _, rest = line.partition(":")
                if name.strip() == "lo":
                    continue
                fields = rest.split()
                if len(fields) >= 9:
                    net["recv"] += int(fields[0])
                    net["sent"] += int(fields[8])
            data["net"] = net
            procs = []
            for entry in os.listdir("/proc"):
                if not entry.isdigit():
                    continue
                try:
                    with open(f"/proc/{entry}/stat") as handle:
                        parts = handle.read().split()
                    name = parts[1].strip("()")
                    ticks = int(parts[13]) + int(parts[14])
                    cores = os.cpu_count() or 1
                    percent = round(ticks / max(1, cpu_total) * 100 * cores, 1) if cpu_total else 0.0
                    procs.append({"pid": int(entry), "name": name, "cpu": min(percent, 100.0 * cores), "mem": 0})
                except Exception:
                    continue
            procs.sort(key=lambda item: item["cpu"], reverse=True)
            data["processes"] = procs[:12]
            return data
        except Exception:
            return data

    async def _sysinfo_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self.monitor_running and self.ws is not None:
            try:
                info = await loop.run_in_executor(None, self._collect_sysinfo)
                await self._send_json({"t": "sysinfo", "data": info})
            except Exception:
                pass
            await asyncio.sleep(2)

    def _start_sysinfo(self) -> None:
        self.monitor_running = True
        if self._sysinfo_task is None or self._sysinfo_task.done():
            self._sysinfo_task = asyncio.create_task(self._sysinfo_loop())

    def _stop_sysinfo(self) -> None:
        self.monitor_running = False
        if self._sysinfo_task is not None:
            self._sysinfo_task.cancel()
            self._sysinfo_task = None

    def _rel(self, path: str) -> str:
        relative = os.path.relpath(path, self.root).replace(os.sep, "/")
        return "" if relative == "." else relative

    async def _fs_list(self, payload: dict) -> None:
        request_id = str(payload.get("id") or "")
        try:
            base = _safe_join(self.root, str(payload.get("path") or ""))
            if not os.path.isdir(base):
                raise ValueError("not a directory")
            items = []
            for entry in os.scandir(base):
                try:
                    is_dir = entry.is_dir()
                    stat = entry.stat()
                    items.append(
                        {
                            "name": entry.name,
                            "path": self._rel(entry.path),
                            "dir": is_dir,
                            "size": 0 if is_dir else stat.st_size,
                            "mtime": stat.st_mtime,
                        }
                    )
                except Exception:
                    continue
            items.sort(key=lambda item: (not item["dir"], item["name"].lower()))
            parent = ""
            if os.path.realpath(base) != os.path.realpath(self.root):
                parent = self._rel(os.path.dirname(base))
            await self._send_json(
                {
                    "t": "fs-list",
                    "id": request_id,
                    "path": self._rel(base),
                    "parent": parent,
                    "items": items,
                    "root": self.root,
                }
            )
        except Exception as exc:
            await self._send_json({"t": "fs-error", "id": request_id, "message": str(exc)})

    async def _fs_mkdir(self, payload: dict) -> None:
        request_id = str(payload.get("id") or "")
        try:
            target = _safe_join(self.root, str(payload.get("path") or ""))
            if not target or target == self.root:
                raise ValueError("invalid directory name")
            os.makedirs(target, exist_ok=True)
            await self._send_json({"t": "fs-ok", "id": request_id, "op": "mkdir", "path": self._rel(target)})
        except Exception as exc:
            await self._send_json({"t": "fs-error", "id": request_id, "message": str(exc)})

    async def _fs_delete(self, payload: dict) -> None:
        request_id = str(payload.get("id") or "")
        try:
            target = _safe_join(self.root, str(payload.get("path") or ""))
            if target == self.root:
                raise ValueError("cannot delete the root directory")
            if os.path.isdir(target):
                os.rmdir(target)
            elif os.path.isfile(target):
                os.remove(target)
            else:
                raise ValueError("path does not exist")
            await self._send_json({"t": "fs-ok", "id": request_id, "op": "delete", "path": self._rel(target)})
        except Exception as exc:
            await self._send_json({"t": "fs-error", "id": request_id, "message": str(exc)})

    def _dispatch_input(self, payload: dict) -> None:
        kind = payload.get("kind")
        action = payload.get("action")
        if kind == "mouse":
            monitor = self._current_monitor()
            if monitor is None:
                return
            x = float(payload.get("x") or 0)
            y = float(payload.get("y") or 0)
            fw = self.frame_w or monitor["w"]
            fh = self.frame_h or monitor["h"]
            rx = int(monitor["left"] + x * monitor["region_w"] / max(1, fw))
            ry = int(monitor["top"] + y * monitor["region_h"] / max(1, fh))
            self.last_input.update({"text": f"mouse {action}", "x": x, "y": y, "ts": time.time()})
            if self._mouse is not None:
                try:
                    from pynput.mouse import Button

                    self._mouse.position = (rx, ry)
                    button_name = str(payload.get("button") or "left")
                    button = {"left": Button.left, "right": Button.right, "middle": Button.middle}.get(
                        button_name, Button.left
                    )
                    if action == "down":
                        self._mouse.press(button)
                    elif action == "up":
                        self._mouse.release(button)
                    elif action == "wheel":
                        self._mouse.scroll(int(payload.get("dx") or 0), int(payload.get("dy") or 0))
                except Exception:
                    pass
            if action in {"down", "up", "wheel"}:
                asyncio.create_task(
                    self._send_json({"t": "input-ack", "kind": "mouse", "action": action, "x": rx, "y": ry})
                )
        elif kind == "key":
            key = str(payload.get("key") or "")
            self.last_input.update({"text": f"key {action} {key}", "ts": time.time()})
            if self._keyboard is not None and key:
                try:
                    from pynput.keyboard import Key

                    special = {
                        "Enter": Key.enter,
                        "Backspace": Key.backspace,
                        "Tab": Key.tab,
                        "Escape": Key.esc,
                        "ArrowUp": Key.up,
                        "ArrowDown": Key.down,
                        "ArrowLeft": Key.left,
                        "ArrowRight": Key.right,
                        "Delete": Key.delete,
                        "Home": Key.home,
                        "End": Key.end,
                        "PageUp": Key.page_up,
                        "PageDown": Key.page_down,
                        "Control": Key.ctrl,
                        "Alt": Key.alt,
                        "Shift": Key.shift,
                        "Meta": Key.cmd,
                    }
                    target = special.get(key, key)
                    if action == "down":
                        self._keyboard.press(target)
                    elif action == "up":
                        self._keyboard.release(target)
                except Exception:
                    pass
            asyncio.create_task(self._send_json({"t": "input-ack", "kind": "key", "action": action, "key": key}))
        elif kind == "text":
            text = str(payload.get("text") or "")
            self.last_input.update({"text": f"text {text[:24]}", "ts": time.time()})
            if self._keyboard is not None and text:
                try:
                    self._keyboard.type(text)
                except Exception:
                    pass
            asyncio.create_task(self._send_json({"t": "input-ack", "kind": "text", "text": text[:64]}))

    async def _handle_auth_request(self, payload: dict) -> None:
        request_id = str(payload.get("request_id") or "")
        mode = str(payload.get("mode") or "adhoc")
        ok = False
        reason = ""
        if self.paused:
            await self._send_json(
                {"t": "auth-result", "request_id": request_id, "ok": False, "reason": "control-paused", "mode": mode}
            )
            return
        if mode == "unattended":
            if self.args.allow_unattended:
                ok = True
            else:
                reason = "unattended-disabled"
        else:
            password = str(payload.get("password") or "")
            if password and secrets.compare_digest(password, self.session_password):
                ok = True
            else:
                reason = "invalid-password"
        await self._send_json(
            {"t": "auth-result", "request_id": request_id, "ok": ok, "reason": reason, "mode": mode}
        )
        if ok and mode == "adhoc" and not self.args.password and not self.args.no_rotate:
            self.session_password = _new_session_password()
            self._print_identity()
            _log("session password rotated")

    async def _handle(self, raw: str) -> None:
        try:
            payload = json.loads(raw)
        except ValueError:
            return
        kind = payload.get("t")
        if kind == "welcome":
            return
        if kind == "auth-request":
            await self._handle_auth_request(payload)
            return
        if kind == "control-pause":
            self.paused = True
            self._persist_paused()
            self._set_status("已暂停接受控制")
            await self._send_json({"t": "control-paused"})
            return
        if kind == "control-resume":
            self.paused = False
            self._persist_paused()
            self._set_status("已恢复接受控制")
            await self._send_json({"t": "control-resumed"})
            return
        if kind == "start":
            try:
                self.selected = int(payload.get("monitor") or 1)
            except Exception:
                self.selected = 1
            self.fps = max(1, min(30, int(payload.get("fps") or self.fps)))
            self.quality = max(20, min(90, int(payload.get("quality") or self.quality)))
            if self.caps.get("screen") and self._monitors:
                if self._capture_task is None or self._capture_task.done():
                    self.streaming = True
                    self._capture_task = asyncio.create_task(self._capture_loop())
            else:
                self.streaming = False
            self._start_sysinfo()
            if payload.get("audio") and self.caps.get("audio"):
                self.audio_enabled = True
                self._start_audio()
            return
        if kind == "stop":
            self.streaming = False
            if self._capture_task is not None:
                self._capture_task.cancel()
                self._capture_task = None
            self.audio_enabled = False
            self._stop_audio()
            self._stop_sysinfo()
            self._close_terms()
            return
        if kind == "monitor-start":
            self._start_sysinfo()
            return
        if kind == "monitor-stop":
            self._stop_sysinfo()
            return
        if kind == "term-open":
            await self._term_open(
                str(payload.get("id") or ""),
                int(payload.get("cols") or 100),
                int(payload.get("rows") or 30),
                str(payload.get("cwd") or ""),
            )
            return
        if kind == "term-data":
            try:
                raw_bytes = base64.b64decode(str(payload.get("data") or ""))
            except Exception:
                raw_bytes = b""
            if raw_bytes:
                self._term_write(str(payload.get("id") or ""), raw_bytes)
            return
        if kind == "term-resize":
            self._term_resize(
                str(payload.get("id") or ""),
                int(payload.get("cols") or 100),
                int(payload.get("rows") or 30),
            )
            return
        if kind == "term-close":
            self._term_close(str(payload.get("id") or ""), notify=False)
            return
        if kind == "fs-list":
            await self._fs_list(payload)
            return
        if kind == "fs-mkdir":
            await self._fs_mkdir(payload)
            return
        if kind == "fs-delete":
            await self._fs_delete(payload)
            return
        if kind == "shutdown":
            self.streaming = False
            self._stop_audio()
            self._stop_sysinfo()
            self._close_terms()
            if self.ws is not None:
                await self.ws.close()
            return
        if kind == "quality":
            self.fps = max(1, min(30, int(payload.get("fps") or self.fps)))
            self.quality = max(20, min(90, int(payload.get("quality") or self.quality)))
            return
        if kind == "monitor":
            self.selected = max(1, int(payload.get("id") or 1))
            self.frame_w = 0
            self.frame_h = 0
            return
        if kind == "audio":
            self.audio_enabled = bool(payload.get("enabled"))
            if self.audio_enabled:
                self._start_audio()
            else:
                self._stop_audio()
            return
        if kind == "input":
            self._dispatch_input(payload)
            return
        if kind == "clipboard":
            text = str(payload.get("text") or "")
            self.clipboard_text = text
            self._clipboard_sent = text
            self.last_input.update({"text": "clipboard set", "ts": time.time()})
            if self._clipboard_mod is not None:
                try:
                    self._clipboard_mod.copy(text)
                except Exception:
                    pass
            await self._send_json({"t": "clipboard", "text": text})
            return
        if kind == "file-upload-begin":
            name = os.path.basename(str(payload.get("name") or "upload.bin"))
            destination = str(payload.get("path") or "").strip()
            if destination:
                target = _safe_join(self.root, destination)
                if os.path.isdir(target):
                    target = os.path.join(target, name)
            else:
                target = _safe_join(self.root, os.path.join("HaoYuanDownloads", name))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            self._upload = open(target, "wb")
            self._upload_path = target
            await self._send_json({"t": "file-upload-ready", "name": name, "path": self._rel(target)})
            return
        if kind == "file-chunk" and self._upload is not None:
            try:
                self._upload.write(base64.b64decode(str(payload.get("data") or "")))
            except Exception:
                pass
            return
        if kind == "file-upload-end" and self._upload is not None:
            try:
                self._upload.close()
            except Exception:
                pass
            path = self._upload_path
            self._upload = None
            self._upload_path = ""
            await self._send_json({"t": "file-saved", "path": path})
            return
        if kind == "file-download":
            path = _safe_join(self.root, str(payload.get("path") or ""))
            if not os.path.isfile(path):
                await self._send_json({"t": "file-error", "message": "file not found", "path": path})
                return
            size = os.path.getsize(path)
            name = os.path.basename(path)
            await self._send_json({"t": "file-download-begin", "name": name, "size": size})
            with open(path, "rb") as handle:
                while True:
                    chunk = handle.read(FILE_CHUNK)
                    if not chunk:
                        break
                    await self._send_json({"t": "file-chunk", "data": base64.b64encode(chunk).decode("ascii")})
            await self._send_json({"t": "file-download-end"})
            return

    async def session(self) -> None:
        parsed = urlparse(self.args.server)
        scheme = "wss" if parsed.scheme in {"https", "wss"} else "ws"
        host = parsed.netloc or parsed.path
        base_path = parsed.path.rstrip("/")
        if base_path.endswith("/remote-desktop/agent"):
            path = base_path
        else:
            path = f"{base_path}/remote-desktop/agent" if base_path else "/remote-desktop/agent"
        url = f"{scheme}://{host}{path}"
        kwargs = {"max_size": MAX_MESSAGE, "ping_interval": 20, "ping_timeout": 20}
        if scheme == "wss" and self.args.insecure:
            import ssl

            kwargs["ssl"] = ssl._create_unverified_context()
        _log(f"connecting to {scheme}://{host}{path}")
        async with websockets.connect(url, **kwargs) as ws:
            self.ws = ws
            self.loop = asyncio.get_running_loop()
            await self._send_json(
                {
                    "t": "auth",
                    "device_id": self.device_id,
                    "device_secret": self.device_secret,
                    "legacy_token": self.args.token or "",
                    "name": self.name,
                    "platform": f"{platform.system()} {platform.release()}",
                    "version": AGENT_VERSION,
                    "monitors": self.monitor_list(),
                    "caps": self.caps,
                    "desktop": self.desktop,
                    "paused": self.paused,
                }
            )
            _log(f"authenticating device {self.device_id}")
            try:
                async for message in ws:
                    if isinstance(message, bytes):
                        continue
                    try:
                        payload = json.loads(message)
                    except ValueError:
                        continue
                    kind = payload.get("t")
                    if kind == "auth-ok":
                        self.authenticated = True
                        self._set_status("已连接控制端（已暂停接受控制）" if self.paused else "已连接控制端")
                        if self._clipboard_task is None or self._clipboard_task.done():
                            self._clipboard_task = asyncio.create_task(self._clipboard_loop())
                        _log(
                            f"authenticated as {payload.get('device_id')} "
                            f"approved={payload.get('approved')}"
                        )
                        continue
                    if kind == "auth-error":
                        self.authenticated = False
                        self._set_status(f"认证失败：{payload.get('message') or payload.get('reason') or 'rejected'}")
                        _log(f"authentication rejected: {payload.get('message') or payload.get('reason')}")
                        raise RuntimeError("authentication rejected")
                    if kind == "auth-request":
                        await self._handle_auth_request(payload)
                        continue
                    await self._handle(message)
            finally:
                self.streaming = False
                self.audio_enabled = False
                self._stop_audio()
                self._stop_sysinfo()
                self._close_terms()
                if self.status == "已连接控制端":
                    self._set_status("控制端连接已断开，等待重连")
                if self._capture_task is not None:
                    self._capture_task.cancel()
                    self._capture_task = None
                if self._clipboard_task is not None:
                    self._clipboard_task.cancel()
                    self._clipboard_task = None
                if self._upload is not None:
                    try:
                        self._upload.close()
                    except Exception:
                        pass
                    self._upload = None
                self.ws = None

    async def run(self) -> None:
        if websockets is None:
            raise SystemExit("missing dependency: pip install websockets")
        attempt = 0
        while True:
            try:
                await self.session()
                attempt = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                attempt += 1
                delay = min(15, attempt * 2)
                self._set_status(f"连接已断开，{delay}s 后重试（第 {attempt} 次）")
                _log(f"disconnected: {exc}; retrying in {delay}s")
                await asyncio.sleep(delay)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="HaoYuan Remote Desktop agent")
    parser.add_argument("--server", default=os.environ.get("HYRD_SERVER", "http://127.0.0.1:8030"), help="Controller base URL")
    parser.add_argument("--token", default=os.environ.get("HYRD_TOKEN", ""), help="Legacy enrollment token (optional, migrated automatically)")
    parser.add_argument("--name", default=os.environ.get("HYRD_NAME", ""), help="Display name")
    parser.add_argument("--root", default=os.environ.get("HYRD_ROOT", os.path.expanduser("~")), help="File transfer root")
    parser.add_argument("--state", default=os.environ.get("HYRD_STATE", ""), help="Path to the local device identity file")
    parser.add_argument("--password", default=os.environ.get("HYRD_PASSWORD", ""), help="Fixed session password (default: random, rotates after each ad-hoc session)")
    parser.add_argument("--reset-id", action="store_true", help="Generate a new device ID and secret")
    parser.add_argument("--no-rotate", action="store_true", help="Do not rotate the session password after a session")
    parser.add_argument(
        "--allow-unattended",
        dest="allow_unattended",
        action="store_true",
        default=os.environ.get("HYRD_ALLOW_UNATTENDED", "1") in {"1", "true", "yes"},
        help="Allow approved devices to connect without a session password",
    )
    parser.add_argument("--no-unattended", dest="allow_unattended", action="store_false", help="Always require the session password")
    parser.add_argument("--synthetic", action="store_true", default=os.environ.get("HYRD_SYNTHETIC", "") in {"1", "true", "yes"}, help="Use a synthetic screen (no display required)")
    parser.add_argument("--synthetic-monitors", type=int, default=2, help="Number of synthetic monitors")
    parser.add_argument("--fps", type=int, default=int(os.environ.get("HYRD_FPS", "12")))
    parser.add_argument("--quality", type=int, default=int(os.environ.get("HYRD_QUALITY", "62")))
    parser.add_argument("--scale", type=float, default=float(os.environ.get("HYRD_SCALE", "1.0")))
    parser.add_argument(
        "--audio-device",
        default=os.environ.get("HYRD_AUDIO_DEVICE", ""),
        help="sounddevice input/loopback device name or index (e.g. a PulseAudio monitor or Stereo Mix)",
    )
    parser.add_argument("--width", default="", help="Accepted for compatibility")
    parser.add_argument("--insecure", action="store_true", help="Skip TLS verification for wss")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    _parse_size(args.width, (0, 0))
    agent = Agent(args)
    try:
        asyncio.run(agent.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
