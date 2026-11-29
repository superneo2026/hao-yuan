from __future__ import annotations

import asyncio
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from configs.configs import (
    SNAPSHOT_ENABLED,
    SNAPSHOT_MAX_BYTES,
    SNAPSHOT_MAX_FILES,
    SNAPSHOTS_DIR,
)
from harness.sandbox import SafeWorkspace

_MUTATING = frozenset(
    {"write_file", "edit_file", "multi_edit", "apply_patch", "delete_path", "move_path"}
)
_FILE_MUTATIONS = frozenset({"write_file", "edit_file", "multi_edit", "apply_patch"})


def _safe_component(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (value or "session"))[:80]


class SnapshotManager:
    """File-level undo for workspace mutations.

    Before the first mutation of a path in a step we copy its previous bytes to
    ``DATA_DIR/snapshots/<session>/`` and record a row. Revert restores the copy
    (or deletes a file that did not exist before). ``run_shell`` writes are not
    covered because a shell command is not path-scoped.
    """

    def __init__(self, harness: Any):
        self.harness = harness
        self.storage = harness.storage
        self.root = Path(SNAPSHOTS_DIR)
        self.root.mkdir(parents=True, exist_ok=True)

    async def capture(
        self,
        session: dict[str, Any],
        call: Any,
        run_id: str,
        state: dict[str, Any],
    ) -> None:
        if not SNAPSHOT_ENABLED:
            return
        paths = self._paths(session, call)
        if not paths:
            return
        seen = state.setdefault("snapshot_seen", set())
        step = int(state.get("total_steps") or 0)
        for path, kind in paths:
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            try:
                rows = await asyncio.to_thread(
                    self._prepare, session, run_id, step, path, kind
                )
            except Exception:
                continue
            for row in rows:
                try:
                    await self.storage.create_file_snapshot(**row)
                except Exception:
                    continue

    def _paths(self, session: dict[str, Any], call: Any) -> list[tuple[str, str]]:
        if call.name not in _MUTATING:
            return []
        args = call.arguments or {}
        workspace = session.get("workspace") or ""
        if not workspace:
            return []
        try:
            sandbox = SafeWorkspace(workspace)
        except Exception:
            return []

        def resolve(value: Any) -> str | None:
            raw = str(value or "").strip()
            if not raw:
                return None
            try:
                return str(sandbox.resolve(raw))
            except Exception:
                return None

        out: list[tuple[str, str]] = []
        if call.name in _FILE_MUTATIONS:
            path = resolve(args.get("path"))
            if path:
                out.append((path, "modified"))
        elif call.name == "delete_path":
            path = resolve(args.get("path"))
            if path:
                out.append((path, "deleted"))
        elif call.name == "move_path":
            src = resolve(args.get("src"))
            if src:
                out.append((src, "moved"))
            dst = resolve(args.get("dst"))
            if dst:
                out.append((dst, "modified"))
        return out

    def _prepare(
        self,
        session: dict[str, Any],
        run_id: str,
        step: int,
        path: str,
        kind: str,
    ) -> list[dict[str, Any]]:
        session_id = str(session.get("id") or "")
        workspace = session.get("workspace") or ""
        target = Path(path)
        session_dir = self.root / _safe_component(session_id)
        session_dir.mkdir(parents=True, exist_ok=True)

        def rel_of(file: Path) -> str:
            try:
                return os.path.relpath(str(file), workspace) if workspace else file.name
            except ValueError:
                return file.name

        def row(
            file: Path,
            size: int,
            blob_path: str,
            existed: bool,
            actual_kind: str,
            note: str = "",
        ) -> dict[str, Any]:
            return {
                "session_id": session_id,
                "run_id": run_id,
                "step": step,
                "path": str(file),
                "rel_path": rel_of(file),
                "kind": actual_kind,
                "existed": existed,
                "size": size,
                "blob_path": blob_path,
                "note": note,
            }

        if target.is_file():
            size = target.stat().st_size
            if size > SNAPSHOT_MAX_BYTES:
                return [row(target, size, "", True, kind, "skipped: file too large")]
            blob = session_dir / f"snap_{uuid.uuid4().hex[:16]}.bin"
            shutil.copy2(target, blob)
            return [row(target, size, str(blob.relative_to(self.root)), True, kind)]

        if target.is_dir():
            files: list[Path] = []
            for current, _dirs, names in os.walk(target):
                for name in names:
                    files.append(Path(current) / name)
                    if len(files) >= max(1, SNAPSHOT_MAX_FILES):
                        break
                if len(files) >= max(1, SNAPSHOT_MAX_FILES):
                    break
            if not files:
                return [row(target, 0, "", True, "dir", "directory")]
            rows: list[dict[str, Any]] = []
            for file in files:
                try:
                    size = file.stat().st_size
                except OSError:
                    continue
                if size > SNAPSHOT_MAX_BYTES:
                    rows.append(row(file, size, "", True, kind, "skipped: file too large"))
                    continue
                blob = session_dir / f"snap_{uuid.uuid4().hex[:16]}.bin"
                try:
                    shutil.copy2(file, blob)
                except OSError:
                    continue
                rows.append(row(file, size, str(blob.relative_to(self.root)), True, kind))
            return rows

        return [row(target, 0, "", False, "created")]

    def _blob_path(self, row: dict[str, Any]) -> Path | None:
        raw = str(row.get("blob_path") or "")
        if not raw:
            return None
        candidate = (self.root / raw).resolve()
        try:
            candidate.relative_to(self.root.resolve())
        except ValueError:
            return None
        return candidate if candidate.is_file() else None

    def _restore(self, row: dict[str, Any]) -> str:
        target = Path(str(row.get("path") or ""))
        name = target.name or str(row.get("rel_path") or "file")
        if int(row.get("existed") or 0):
            blob = self._blob_path(row)
            if blob is None:
                note = row.get("note") or "original bytes were not saved"
                return f"cannot restore `{name}`: {note}"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(blob, target)
            return f"restored `{name}`"
        if target.is_file():
            target.unlink()
            return f"removed `{name}` (created this run)"
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            return f"removed directory `{name}` (created this run)"
        return f"`{name}` was already absent"

    async def revert_snapshot(self, session_id: str, snapshot_id: str) -> str:
        row = await self.storage.get_file_snapshot(snapshot_id)
        if not row or row.get("session_id") != session_id:
            return "snapshot not found"
        return await asyncio.to_thread(self._restore, row)

    async def revert_step(self, session_id: str, step: int | None = None) -> list[str]:
        if step is None:
            step = await self.storage.latest_file_snapshot_step(session_id)
            if step is None:
                return []
        rows = await self.storage.file_snapshots_for_step(session_id, int(step))
        messages: list[str] = []
        for row in rows:
            try:
                messages.append(await asyncio.to_thread(self._restore, row))
            except Exception as exc:
                messages.append(f"restore failed for {row.get('rel_path')}: {exc}")
        return messages

    async def purge(self, session_id: str) -> None:
        shutil.rmtree(self.root / _safe_component(session_id), ignore_errors=True)
