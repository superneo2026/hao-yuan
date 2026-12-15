from __future__ import annotations

import os
import tempfile
from collections import deque
from pathlib import Path
from typing import Any


class WorkspaceError(Exception):
    pass


class SafeWorkspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.audit: list[dict[str, Any]] = []

    def _record(self, action: str, path: object, allowed: bool, reason: str = "") -> None:
        self.audit.append(
            {
                "action": action,
                "path": str(path or ""),
                "allowed": allowed,
                "reason": reason,
            }
        )

    def resolve(self, relative_path: str | None) -> Path:
        raw = (relative_path or ".").strip()
        candidate = Path(raw)
        if candidate.is_absolute():
            target = candidate.resolve()
        else:
            target = (self.root / candidate).resolve()
        if target != self.root and self.root not in target.parents:
            self._record("resolve", relative_path, False, "path escapes workspace")
            raise WorkspaceError(f"path escapes workspace: {relative_path}")
        return target

    def relative(self, target: Path) -> str:
        try:
            rel = target.resolve().relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError(f"path outside workspace: {target}") from exc
        return str(rel).replace("\\", "/") or "."

    def lexical_relative(self, path: str | None) -> str:
        """Relative path that keeps symlink names instead of resolving them."""
        raw = (path or ".").strip().replace("\\", "/")
        candidate = Path(raw)
        target = candidate if candidate.is_absolute() else self.root / candidate
        normalized = Path(os.path.normpath(str(target)))
        try:
            rel = normalized.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError(f"path escapes workspace: {path}") from exc
        return str(rel).replace("\\", "/") or "."

    def read_text(self, relative_path: str, max_chars: int = 200_000) -> str:
        target = self.resolve(relative_path)
        if not target.exists():
            raise WorkspaceError(f"file not found: {relative_path}")
        if not target.is_file():
            raise WorkspaceError(f"not a file: {relative_path}")
        text = target.read_text(encoding="utf-8", errors="replace")
        if len(text) > max_chars:
            return text[:max_chars] + f"\n... [truncated, original {len(text)} chars]"
        return text

    def write_text(self, relative_path: str, content: str, newline: str | None = None) -> Path:
        target = self.resolve(relative_path)
        self._record("write", relative_path, True)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            mode = target.stat().st_mode & 0o777
        except FileNotFoundError:
            mode = 0o644
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp_", suffix=".swp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            # mkstemp creates 0600 files, which web servers (nginx/web-data)
            # cannot read. Keep the original mode, or default to 0644.
            os.chmod(tmp, mode)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return target

    def delete(self, relative_path: str, recursive: bool = False) -> str:
        import shutil

        target = self.resolve(relative_path)
        self._record("delete", relative_path, True)
        if target == self.root:
            self._record("delete", relative_path, False, "refusing to delete workspace root")
            raise WorkspaceError("refusing to delete workspace root")
        if target.is_dir():
            if recursive:
                shutil.rmtree(target)
                return f"deleted directory {relative_path}"
            target.rmdir()
            return f"deleted empty directory {relative_path}"
        if target.is_file():
            target.unlink()
            return f"deleted file {relative_path}"
        raise WorkspaceError(f"path not found: {relative_path}")

    def move(self, src: str, dst: str) -> str:
        import shutil

        source = self.resolve(src)
        target = self.resolve(dst)
        if not source.exists():
            raise WorkspaceError(f"source not found: {src}")
        self._record("move", f"{src} -> {dst}", True)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        return f"moved {src} -> {dst}"

    def list_dir(self, relative_path: str | None = None) -> list[dict[str, Any]]:
        target = self.resolve(relative_path)
        if not target.exists():
            raise WorkspaceError(f"directory not found: {relative_path or '.'}")
        if not target.is_dir():
            raise WorkspaceError(f"not a directory: {relative_path or '.'}")
        items = []
        for child in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
            try:
                stat = child.stat()
            except OSError:
                continue
            items.append(
                {
                    "name": child.name,
                    "path": self.relative(child),
                    "type": "dir" if child.is_dir() else "file",
                    "size": stat.st_size if child.is_file() else 0,
                    "mtime": int(stat.st_mtime),
                }
            )
        return items

    def tree(self, max_entries: int = 2000, max_depth: int = 8) -> list[dict[str, Any]]:
        skip = {
            ".git", "node_modules", "__pycache__", ".venv", "venv", "env1", "dist", "build",
            ".pytest_cache", ".idea", ".vscode", ".next", ".cache",
            "proc", "sys", "dev", "run", "lost+found",
        }
        out: list[dict[str, Any]] = []
        queue: deque[tuple[Path, int]] = deque([(self.root, 0)])

        while queue and len(out) < max_entries:
            directory, depth = queue.popleft()
            if depth >= max_depth:
                continue
            try:
                children = sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
            except OSError:
                continue
            for child in children:
                if len(out) >= max_entries:
                    break
                if child.name in skip:
                    continue
                try:
                    stat = child.stat()
                except OSError:
                    continue
                is_symlink = child.is_symlink()
                is_dir = child.is_dir()
                try:
                    rel = str(child.relative_to(self.root)).replace("\\", "/")
                except ValueError:
                    continue
                out.append(
                    {
                        "name": child.name,
                        "path": rel,
                        "type": "dir" if is_dir else "file",
                        "size": stat.st_size if child.is_file() else 0,
                        "mtime": int(stat.st_mtime),
                    }
                )
                # Never follow directory symlinks: avoids duplicate paths and cycles.
                if is_dir and not is_symlink and depth + 1 < max_depth:
                    queue.append((child, depth + 1))
        return out
