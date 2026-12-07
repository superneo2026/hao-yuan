from __future__ import annotations

import asyncio
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from configs.configs import DATA_DIR

_MAX_JOBS = 200
_TAIL_CHARS = 1200


def _safe_component(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value or "session")[:80]


@dataclass
class Job:
    id: str
    session_id: str
    command: str
    workspace: str
    output_path: str
    started_at: float = field(default_factory=time.time)
    status: str = "running"
    exit_code: int | None = None
    finished_at: float | None = None
    timeout: float | None = None
    timed_out: bool = False
    error: str = ""
    process: subprocess.Popen[bytes] | None = None

    @property
    def elapsed(self) -> float:
        return (self.finished_at or time.time()) - self.started_at


class JobManager:
    """Runs shell commands in the background and reports completion into the session.

    Opencode-style background work: a long build/training/eval command must not
    block the agent turn. The model gets the job id and log path immediately, and
    a ``job.finished`` notice is injected into its next step.
    """

    def __init__(self, harness: Any):
        self.harness = harness
        self.root = Path(DATA_DIR) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, Job] = {}
        self.notes: dict[str, list[str]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self) -> None:
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            self.loop = None

    def start(
        self,
        session: dict[str, Any],
        command: str,
        workspace: str,
        env: dict[str, str],
        popen_kwargs: dict[str, Any],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        session_id = str(session.get("id") or "")
        job_id = "job_" + uuid.uuid4().hex[:12]
        out_dir = self.root / _safe_component(session_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        output_path = out_dir / f"{job_id}.log"
        process = subprocess.Popen(
            command,
            shell=True,
            cwd=workspace or None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            **popen_kwargs,
        )
        job = Job(
            id=job_id,
            session_id=session_id,
            command=command,
            workspace=workspace,
            output_path=str(output_path),
            timeout=timeout if timeout and timeout > 0 else None,
            process=process,
        )
        self.jobs[job_id] = job
        self._prune()
        threading.Thread(target=self._watch, args=(job,), daemon=True).start()
        return {
            "job_id": job_id,
            "pid": process.pid,
            "output_path": str(output_path),
            "status": "running",
        }

    def _watch(self, job: Job) -> None:
        stream = job.process.stdout if job.process else None
        try:
            with open(job.output_path, "wb") as handle:
                def _pump() -> None:
                    try:
                        while stream is not None:
                            chunk = stream.read(8192)
                            if not chunk:
                                break
                            handle.write(chunk)
                            handle.flush()
                    except Exception as exc:  # pragma: no cover - IO edge
                        job.error = str(exc)

                pump = threading.Thread(target=_pump, daemon=True)
                pump.start()
                try:
                    job.process.wait(timeout=job.timeout)  # type: ignore[union-attr]
                except subprocess.TimeoutExpired:
                    job.timed_out = True
                    self._kill(job)
                    try:
                        job.process.wait(timeout=10)  # type: ignore[union-attr]
                    except Exception:
                        pass
                pump.join(timeout=5)
        except Exception as exc:  # pragma: no cover - defensive
            job.error = str(exc)
        job.exit_code = job.process.returncode if job.process else None
        if job.timed_out:
            job.status = "timeout"
        elif job.exit_code == 0:
            job.status = "done"
        else:
            job.status = "failed"
        job.finished_at = time.time()
        self._notify(job)

    def _kill(self, job: Job) -> None:
        process = job.process
        if process is None or process.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    capture_output=True,
                )
            else:
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                except Exception:
                    process.kill()
        except Exception:
            pass

    def _read_tail(self, path: str, max_chars: int = _TAIL_CHARS) -> str:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return text[-max_chars:]

    def _notify(self, job: Job) -> None:
        tail = self._read_tail(job.output_path)
        header = (
            f"[system job.finished] job {job.id} {job.status} (exit {job.exit_code}) "
            f"in {job.elapsed:.1f}s.\ncommand: {job.command}\nlog: {job.output_path}"
        )
        if job.timed_out and job.timeout:
            header += f"\n[timeout after {int(job.timeout)}s; process tree terminated]"
        if job.error:
            header += f"\n[error] {job.error}"
        if tail.strip():
            header += "\n[tail]\n" + tail.strip()
        self.notes.setdefault(job.session_id, []).append(header)
        if self.loop is not None and not self.loop.is_closed():
            payload = {
                "job_id": job.id,
                "status": job.status,
                "exit_code": job.exit_code,
                "output_path": job.output_path,
                "command": job.command[:300],
                "elapsed_s": round(job.elapsed, 1),
                "timed_out": job.timed_out,
            }
            try:
                asyncio.run_coroutine_threadsafe(
                    self.harness.events.emit(job.session_id, "job.finished", payload),
                    self.loop,
                )
            except Exception:
                pass

    def drain(self, session_id: str) -> list[str]:
        return self.notes.pop(session_id, [])

    def notify(self, session_id: str, text: str) -> None:
        """Queue a harness notice (background job or subagent) for the next turn."""
        if text:
            self.notes.setdefault(session_id, []).append(text)

    def _session_jobs(self, session_id: str) -> list[Job]:
        return [job for job in self.jobs.values() if job.session_id == session_id]

    def describe(self, session_id: str) -> str:
        jobs = self._session_jobs(session_id)
        if not jobs:
            return "[job] no background jobs for this session"
        lines = ["[job] background jobs:"]
        for job in sorted(jobs, key=lambda item: item.started_at):
            lines.append(
                f"- {job.id} {job.status} exit={job.exit_code} {job.elapsed:.1f}s "
                f"| {job.command[:120]} | log: {job.output_path}"
            )
        return "\n".join(lines)

    def read_output(self, session_id: str, job_id: str, max_chars: int = 4000) -> str:
        job = self.jobs.get(job_id)
        if not job or job.session_id != session_id:
            return f"[job] not found: {job_id}"
        limit = max(200, min(int(max_chars or 4000), 20000))
        tail = self._read_tail(job.output_path, limit)
        head = f"[job] {job.id} {job.status} exit={job.exit_code} {job.elapsed:.1f}s\n"
        return head + (tail.strip() or "(no output yet)")

    def stop(self, session_id: str, job_id: str) -> str:
        job = self.jobs.get(job_id)
        if not job or job.session_id != session_id:
            return f"[job] not found: {job_id}"
        if job.process is not None and job.process.poll() is None:
            self._kill(job)
            return f"[job] stopping {job.id} (pid {job.process.pid})"
        return f"[job] {job.id} already {job.status}"

    def cancel_session(self, session_id: str) -> int:
        """Kill every still-running background job owned by a session.

        Called when a run is cancelled/errored so a long download or build does
        not survive as an orphan process competing for resources after the user
        has moved on.
        """
        stopped = 0
        for job in list(self.jobs.values()):
            if job.session_id == session_id and job.status == "running":
                if job.process is not None and job.process.poll() is None:
                    self._kill(job)
                    stopped += 1
        return stopped

    def _prune(self) -> None:
        if len(self.jobs) <= _MAX_JOBS:
            return
        finished = sorted(
            (job for job in self.jobs.values() if job.status != "running"),
            key=lambda item: item.finished_at or item.started_at,
        )
        for job in finished[: len(self.jobs) - _MAX_JOBS]:
            self.jobs.pop(job.id, None)

    async def shutdown(self) -> None:
        for job in list(self.jobs.values()):
            if job.status == "running":
                self._kill(job)
