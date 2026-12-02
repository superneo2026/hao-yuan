from __future__ import annotations

import asyncio
import codecs
import json
import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, WebSocket

from extensions.common import fail, ok

try:  # POSIX only; Windows has no pty module.
    import fcntl
    import pty
    import struct
    import termios

    _POSIX = True
except ImportError:  # pragma: no cover - exercised only on Windows
    _POSIX = False

try:  # ConPTY backend for Windows. Optional so Linux installs stay light.
    from winpty import PtyProcess

    _WINPTY = True
except ImportError:  # pragma: no cover - depends on optional dependency
    PtyProcess = None  # type: ignore[assignment]
    _WINPTY = False

DEFAULT_ROWS = 24
DEFAULT_COLS = 80
READ_CHUNK = 65536
CLIENT_QUEUE_SIZE = 1024
MAX_SCROLLBACK = int(os.getenv("HAOYUAN_TERMINAL_SCROLLBACK", "600000"))
IDLE_TTL = float(os.getenv("HAOYUAN_TERMINAL_IDLE_TTL", str(72 * 3600)))
ENDED_TTL = float(os.getenv("HAOYUAN_TERMINAL_ENDED_TTL", str(24 * 3600)))
MAX_SESSIONS = int(os.getenv("HAOYUAN_TERMINAL_MAX_SESSIONS", "40"))
_SHELL_CANDIDATES = ("/bin/bash", "/bin/zsh", "/bin/sh")
_WINDOWS_SHELL_CANDIDATES = ("powershell.exe", "pwsh.exe", "cmd.exe")


def _resolve_shell() -> str:
    explicit = (os.environ.get("HAOYUAN_TERMINAL_SHELL") or "").strip()
    if explicit and (os.path.exists(explicit) or shutil.which(explicit)):
        return explicit
    if _POSIX:
        shell = (os.environ.get("SHELL") or "").strip()
        if shell and os.path.exists(shell):
            return shell
        for candidate in _SHELL_CANDIDATES:
            if os.path.exists(candidate):
                return candidate
        return "/bin/sh"
    comspec = (os.environ.get("COMSPEC") or "").strip()
    if comspec and os.path.exists(comspec):
        return comspec
    for candidate in _WINDOWS_SHELL_CANDIDATES:
        found = shutil.which(candidate)
        if found:
            return found
    return "cmd.exe"


def _windows_shell_argv(shell: str) -> list[str]:
    name = os.path.basename(shell).lower()
    if name in {"cmd.exe", "cmd"}:
        return [shell, "/Q", "/K", "chcp 65001>nul"]
    if name in {"powershell.exe", "pwsh.exe", "powershell", "pwsh"}:
        return [
            shell,
            "-NoLogo",
            "-NoExit",
            "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $OutputEncoding=[Text.Encoding]::UTF8",
        ]
    return [shell]


def _returncode(process: Any) -> int | None:
    if _POSIX:
        return process.poll()
    try:
        return getattr(process, "exitstatus", None)
    except Exception:
        return None


def _resolve_cwd(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if candidate:
        try:
            resolved = os.path.realpath(os.path.expanduser(candidate))
            if os.path.isdir(resolved):
                return resolved
        except OSError:
            pass
    home = os.path.expanduser("~")
    return home if os.path.isdir(home) else os.getcwd()


def _child_env(cwd: str) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "TERM_PROGRAM": "haoyuan-terminal",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PWD": cwd,
        }
    )
    return env


def _set_winsize(handle: Any, rows: int, cols: int) -> None:
    rows = max(1, min(int(rows or DEFAULT_ROWS), 500))
    cols = max(1, min(int(cols or DEFAULT_COLS), 1000))
    if _POSIX:
        fcntl.ioctl(handle, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        return
    handle.setwinsize(rows, cols)


def _write_terminal(handle: Any, text: str) -> None:
    if _POSIX:
        os.write(handle, text.encode("utf-8"))
    else:
        handle.write(text)


def _spawn_posix(cwd: str, rows: int, cols: int) -> tuple[int, subprocess.Popen[bytes], str]:
    master, slave = pty.openpty()
    _set_winsize(master, rows, cols)
    shell = _resolve_shell()
    try:
        process = subprocess.Popen(
            [shell],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=cwd,
            env=_child_env(cwd),
            start_new_session=True,
            close_fds=True,
        )
    except Exception:
        os.close(master)
        os.close(slave)
        raise
    os.close(slave)
    return master, process, shell


def _spawn_winpty(cwd: str, rows: int, cols: int) -> tuple[Any, Any, str]:
    shell = _resolve_shell()
    process = PtyProcess.spawn(
        _windows_shell_argv(shell),
        cwd=cwd,
        env=_child_env(cwd),
        dimensions=(max(1, rows), max(1, cols)),
    )
    return process, process, shell


def spawn_terminal(cwd: str, rows: int = DEFAULT_ROWS, cols: int = DEFAULT_COLS) -> tuple[Any, Any, str]:
    """Spawn an interactive shell attached to a fresh PTY (POSIX or ConPTY)."""
    if _POSIX:
        return _spawn_posix(cwd, rows, cols)
    if _WINPTY:
        return _spawn_winpty(cwd, rows, cols)
    raise RuntimeError(
        "The integrated terminal requires the 'pywinpty' package on Windows. "
        "Run `pip install pywinpty` and restart the service."
    )


def terminate_terminal(master: Any, process: Any) -> None:
    if not _POSIX:
        try:
            process.terminate(force=True)
        except Exception:
            pass
        try:
            process.close(force=True)
        except Exception:
            pass
        return
    try:
        os.close(master)
    except OSError:
        pass
    if process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            process.terminate()
        except OSError:
            pass
    try:
        process.wait(timeout=2)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            process.kill()
        except OSError:
            pass


@dataclass
class _Client:
    ws: WebSocket
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=CLIENT_QUEUE_SIZE))


@dataclass
class TerminalSession:
    id: str
    master: Any
    process: Any
    shell: str
    cwd: str
    created_at: float
    last_active: float
    title: str = ""
    seq: int = 0
    chunks: deque = field(default_factory=deque)
    size: int = 0
    clients: dict = field(default_factory=dict)
    reader: asyncio.Task | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    decoder: Any = None
    ended: bool = False
    exit_code: int | None = None
    ended_at: float = 0.0

    def append(self, text: str) -> int:
        self.seq += 1
        self.chunks.append((self.seq, text))
        self.size += len(text)
        while self.size > MAX_SCROLLBACK and self.chunks:
            _, removed = self.chunks.popleft()
            self.size -= len(removed)
        return self.seq

    def replay_since(self, last_seq: int) -> tuple[list[tuple[int, str]], bool]:
        items = [(seq, text) for seq, text in self.chunks if seq > last_seq]
        oldest = self.chunks[0][0] if self.chunks else self.seq + 1
        truncated = bool(self.chunks) and last_seq < oldest - 1
        return items, truncated


def _notify(client: _Client) -> None:
    try:
        client.queue.put_nowait(None)
    except asyncio.QueueFull:
        try:
            client.queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
        try:
            client.queue.put_nowait(None)
        except asyncio.QueueFull:
            pass


class TerminalManager:
    """Keeps PTY sessions alive independently of browser connections.

    A session survives WebSocket disconnects (page refresh, browser or client
    reboot) and keeps buffering scrollback until it is explicitly closed, the
    shell exits, or the idle TTL expires. Reattaching replays missed output.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, TerminalSession] = {}
        self._lock = asyncio.Lock()
        self._cleanup: asyncio.Task | None = None

    def get(self, session_id: str | None) -> TerminalSession | None:
        if not session_id:
            return None
        return self._sessions.get(session_id)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "id": session.id,
                "title": session.title,
                "cwd": session.cwd,
                "pid": session.process.pid,
                "created_at": session.created_at,
                "last_active": session.last_active,
                "attached": len(session.clients),
                "ended": session.ended,
                "exit_code": session.exit_code,
                "seq": session.seq,
            }
            for session in sorted(self._sessions.values(), key=lambda item: item.created_at)
        ]

    def _ensure_cleanup(self) -> None:
        if self._cleanup is None or self._cleanup.done():
            self._cleanup = asyncio.create_task(self._cleanup_loop())

    async def create(self, cwd: str, rows: int, cols: int) -> TerminalSession:
        if not (_POSIX or _WINPTY):
            raise RuntimeError(
                "The integrated terminal requires the 'pywinpty' package on Windows. "
                "Run `pip install pywinpty` and restart the service."
            )
        async with self._lock:
            self._evict_for_capacity()
            master, process, shell = spawn_terminal(cwd, rows, cols)
            now = time.time()
            session = TerminalSession(
                id="t_" + uuid.uuid4().hex,
                master=master,
                process=process,
                shell=shell,
                cwd=cwd,
                created_at=now,
                last_active=now,
                title=os.path.basename(shell),
                decoder=codecs.getincrementaldecoder("utf-8")(errors="replace"),
            )
            self._sessions[session.id] = session
            session.reader = asyncio.create_task(self._read_loop(session))
            self._ensure_cleanup()
            return session

    def _evict_for_capacity(self) -> None:
        while len(self._sessions) >= MAX_SESSIONS:
            idle = [session for session in self._sessions.values() if not session.clients]
            if not idle:
                raise RuntimeError("terminal session limit reached; close an existing terminal first")
            victim = min(idle, key=lambda item: (0 if item.ended else 1, item.last_active))
            self._sessions.pop(victim.id, None)
            self._terminate(victim)

    def _terminate(self, session: TerminalSession) -> None:
        terminate_terminal(session.master, session.process)
        session.ended = True
        session.exit_code = _returncode(session.process)
        session.ended_at = time.time()
        if session.reader and not session.reader.done():
            session.reader.cancel()
        for client in list(session.clients.values()):
            _notify(client)
        session.clients.clear()

    async def attach(self, session: TerminalSession, ws: WebSocket, rows: int, cols: int, last_seq: int) -> _Client:
        client = _Client(ws=ws)
        async with session.lock:
            try:
                _set_winsize(session.master, rows, cols)
            except OSError:
                pass
            replay, truncated = session.replay_since(max(0, last_seq))
            session.clients[id(client)] = client
            session.last_active = time.time()
            seq = session.seq
            ended = session.ended
            exit_code = session.exit_code
        try:
            await _send(
                ws,
                {
                    "type": "ready",
                    "session_id": session.id,
                    "shell": os.path.basename(session.shell),
                    "cwd": session.cwd,
                    "title": session.title,
                    "pid": session.process.pid,
                    "seq": seq,
                    "ended": ended,
                    "exit_code": exit_code,
                    "truncated": truncated,
                    "replay": sum(len(text) for _, text in replay),
                },
            )
            if replay:
                await ws.send_text(
                    json.dumps(
                        {
                            "type": "output",
                            "data": "".join(text for _, text in replay),
                            "seq": replay[-1][0],
                        },
                        ensure_ascii=False,
                    )
                )
        except Exception:
            async with session.lock:
                session.clients.pop(id(client), None)
            raise
        if ended:
            _notify(client)
        return client

    async def detach(self, session: TerminalSession, client: _Client) -> None:
        async with session.lock:
            session.clients.pop(id(client), None)
            session.last_active = time.time()

    async def send_loop(self, session: TerminalSession, client: _Client) -> None:
        while True:
            item = await client.queue.get()
            if item is None:
                try:
                    await _send(client.ws, {"type": "exit", "code": session.exit_code})
                except Exception:
                    pass
                return
            seq, text = item
            try:
                await client.ws.send_text(
                    json.dumps({"type": "output", "data": text, "seq": seq}, ensure_ascii=False)
                )
            except Exception:
                return

    async def receive_loop(self, session: TerminalSession, client: _Client) -> None:
        while True:
            raw = await client.ws.receive_text()
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            kind = message.get("type")
            if kind == "input":
                data = message.get("data")
                if isinstance(data, str) and data:
                    try:
                        _write_terminal(session.master, data)
                    except (OSError, EOFError):
                        return
                    session.last_active = time.time()
            elif kind == "resize":
                try:
                    _set_winsize(
                        session.master,
                        int(message.get("rows") or DEFAULT_ROWS),
                        int(message.get("cols") or DEFAULT_COLS),
                    )
                except (ValueError, OSError):
                    pass
                session.last_active = time.time()
            elif kind == "ping":
                await _send(client.ws, {"type": "pong", "pid": _returncode(session.process)})
            elif kind in {"close", "kill"}:
                await self.close_session(session)
                return
            elif kind == "signal":
                sig = str(message.get("signal") or "").upper()
                if sig in {"INT", "TERM", "KILL"}:
                    if _POSIX:
                        try:
                            os.killpg(os.getpgid(session.process.pid), getattr(signal, f"SIG{sig}"))
                        except (ProcessLookupError, OSError):
                            pass
                    elif sig == "INT":
                        try:
                            _write_terminal(session.master, "\x03")
                        except (OSError, EOFError):
                            pass
                    else:
                        terminate_terminal(session.master, session.process)

    async def _deliver(self, session: TerminalSession, chunk: bytes) -> None:
        text = session.decoder.decode(chunk)
        if not text:
            return
        async with session.lock:
            seq = session.append(text)
            session.last_active = time.time()
            for client in list(session.clients.values()):
                try:
                    client.queue.put_nowait((seq, text))
                except asyncio.QueueFull:
                    try:
                        client.queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        client.queue.put_nowait((seq, text))
                    except asyncio.QueueFull:
                        pass

    def _mark_ended(self, session: TerminalSession) -> None:
        session.ended = True
        session.exit_code = _returncode(session.process)
        session.ended_at = time.time()
        for client in list(session.clients.values()):
            _notify(client)

    async def _read_loop(self, session: TerminalSession) -> None:
        if _POSIX:
            await self._read_loop_posix(session)
        else:
            await self._read_loop_winpty(session)

    async def _read_loop_posix(self, session: TerminalSession) -> None:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes] = asyncio.Queue()
        stopped = False

        def on_readable() -> None:
            nonlocal stopped
            if stopped:
                return
            try:
                chunk = os.read(session.master, READ_CHUNK)
            except OSError:
                chunk = b""
            if not chunk:
                stopped = True
                try:
                    loop.remove_reader(session.master)
                except Exception:
                    pass
            queue.put_nowait(chunk)

        try:
            loop.add_reader(session.master, on_readable)
        except Exception:
            self._mark_ended(session)
            return

        try:
            while True:
                chunk = await queue.get()
                if not chunk:
                    break
                await self._deliver(session, chunk)
        finally:
            stopped = True
            try:
                loop.remove_reader(session.master)
            except Exception:
                pass
            self._mark_ended(session)

    async def _read_loop_winpty(self, session: TerminalSession) -> None:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes] = asyncio.Queue()
        stop = threading.Event()

        def reader() -> None:
            while not stop.is_set():
                try:
                    data = session.master.read(READ_CHUNK)
                except (EOFError, OSError):
                    break
                except Exception:
                    break
                if not data:
                    break
                loop.call_soon_threadsafe(queue.put_nowait, data.encode("utf-8", "replace"))
            loop.call_soon_threadsafe(queue.put_nowait, b"")

        thread = threading.Thread(target=reader, name=f"haoyuan-term-{session.id}", daemon=True)
        thread.start()
        try:
            while True:
                chunk = await queue.get()
                if not chunk:
                    break
                await self._deliver(session, chunk)
        finally:
            stop.set()
            try:
                session.master.close(force=True)
            except Exception:
                pass
            self._mark_ended(session)

    async def close_session(self, session: TerminalSession) -> None:
        async with self._lock:
            self._sessions.pop(session.id, None)
        self._terminate(session)

    async def close_by_id(self, session_id: str) -> bool:
        session = self._sessions.get(session_id)
        if session is None:
            return False
        await self.close_session(session)
        return True

    async def _cleanup_loop(self) -> None:
        while True:
            await asyncio.sleep(60)
            now = time.time()
            victims: list[TerminalSession] = []
            for session in list(self._sessions.values()):
                if session.ended and now - session.ended_at > ENDED_TTL:
                    victims.append(session)
                elif not session.clients and now - session.last_active > IDLE_TTL:
                    victims.append(session)
            for session in victims:
                await self.close_session(session)

    async def shutdown(self) -> None:
        if self._cleanup and not self._cleanup.done():
            self._cleanup.cancel()
        for session in list(self._sessions.values()):
            await self.close_session(session)


terminal_manager = TerminalManager()

router = APIRouter(prefix="/api", tags=["terminal"])


@router.get("/terminal/sessions")
async def list_terminal_sessions():
    return ok({"sessions": terminal_manager.describe()})


@router.delete("/terminal/sessions/{session_id}")
async def delete_terminal_session(session_id: str):
    closed = await terminal_manager.close_by_id(session_id)
    if not closed:
        return fail("terminal session not found", 404)
    return ok({"id": session_id, "closed": True})


async def _send(ws: WebSocket, payload: dict[str, Any]) -> None:
    await ws.send_text(json.dumps(payload, ensure_ascii=False))


async def terminal_endpoint(ws: WebSocket):
    await ws.accept()

    if not (_POSIX or _WINPTY):
        await _send(
            ws,
            {
                "type": "error",
                "message": (
                    "The integrated terminal requires the 'pywinpty' package on Windows. "
                    "Run `pip install pywinpty` and restart the service."
                ),
            },
        )
        await ws.close(code=1011)
        return

    query = ws.query_params
    cwd = _resolve_cwd(query.get("cwd"))
    try:
        rows = int(query.get("rows") or DEFAULT_ROWS)
        cols = int(query.get("cols") or DEFAULT_COLS)
    except ValueError:
        rows, cols = DEFAULT_ROWS, DEFAULT_COLS
    try:
        last_seq = int(query.get("last_seq") or 0)
    except ValueError:
        last_seq = 0

    session = terminal_manager.get((query.get("session_id") or "").strip())
    created = False
    if session is None:
        try:
            session = await terminal_manager.create(cwd, rows, cols)
            created = True
        except Exception as exc:  # pragma: no cover - environment dependent
            await _send(ws, {"type": "error", "message": f"Failed to start terminal: {exc}"})
            await ws.close(code=1011)
            return

    try:
        client = await terminal_manager.attach(session, ws, rows, cols, 0 if created else last_seq)
    except Exception:
        if created:
            await terminal_manager.close_session(session)
        return

    sender = asyncio.create_task(terminal_manager.send_loop(session, client))
    receiver = asyncio.create_task(terminal_manager.receive_loop(session, client))
    try:
        done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            try:
                task.result()
            except BaseException:
                pass
        for task in pending:
            task.cancel()
        for task in pending:
            try:
                await task
            except BaseException:
                pass
    except Exception:
        pass
    finally:
        await terminal_manager.detach(session, client)
        for task in (sender, receiver):
            if not task.done():
                task.cancel()
        try:
            await ws.close()
        except Exception:
            pass
