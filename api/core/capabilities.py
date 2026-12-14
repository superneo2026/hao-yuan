from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)


class CapabilityProvider(Protocol):
    """A decoupled provider that compiles one capability plane into a snapshot.

    ``snapshot`` must be cheap enough to call on demand and must not block on
    network I/O. If it raises, the registry keeps serving the last known good
    snapshot so the rest of the system keeps working.
    """

    def snapshot(self) -> dict[str, Any]: ...


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class CapabilityRegistry:
    """Registry of capability planes with last-good snapshots and health.

    This is the seam that keeps roles, teams and the AI supervisor decoupled:
    consumers read immutable snapshots, providers can fail independently, and a
    failure never tears down the other planes.
    """

    def __init__(self) -> None:
        self._providers: dict[str, CapabilityProvider] = {}
        self._last_good: dict[str, dict[str, Any]] = {}
        self._status: dict[str, dict[str, Any]] = {}
        self._subscribers: list[Callable[[str, str, dict[str, Any]], None]] = []

    def register(self, kind: str, provider: CapabilityProvider) -> None:
        self._providers[kind] = provider
        self._status.setdefault(
            kind, {"status": "unknown", "updated_at": "", "error": "", "last_good_at": ""}
        )

    def providers(self) -> list[str]:
        return list(self._providers)

    def subscribe(self, callback: Callable[[str, str, dict[str, Any]], None]) -> None:
        """Receive (kind, status, detail) on ok<->degraded transitions."""
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def _notify(self, kind: str, status: str, detail: dict[str, Any]) -> None:
        for callback in list(self._subscribers):
            try:
                callback(kind, status, detail)
            except Exception:  # noqa: BLE001 - a bad subscriber must not break the registry
                log.debug("capability subscriber failed", exc_info=True)

    def snapshot(self, kind: str) -> dict[str, Any]:
        provider = self._providers.get(kind)
        if provider is None:
            return {}
        previous = self._status.get(kind, {}).get("status")
        try:
            data = provider.snapshot()
        except Exception as exc:  # noqa: BLE001 - degrade, never propagate
            status = self._status.setdefault(kind, {})
            status.update({"status": "degraded", "updated_at": _now(), "error": str(exc)[:300]})
            log.warning("capability %s degraded: %s", kind, exc)
            if previous != "degraded":
                self._notify(kind, "degraded", {"error": str(exc)[:300]})
            return dict(self._last_good.get(kind, {}))
        self._last_good[kind] = data
        status = self._status.setdefault(kind, {})
        recovered = previous == "degraded"
        status.update({"status": "ok", "updated_at": _now(), "error": "", "last_good_at": _now()})
        if recovered:
            self._notify(kind, "ok", {"recovered": True})
        return data

    def invalidate(self, kind: str | None = None) -> None:
        """Refresh snapshots after a definition change (best-effort)."""
        for name in ([kind] if kind else list(self._providers)):
            try:
                self.snapshot(name)
            except Exception:  # noqa: BLE001 - invalidate must stay non-fatal
                continue

    def health(self) -> dict[str, Any]:
        modules: dict[str, Any] = {}
        degraded = False
        for kind in list(self._providers):
            data = self.snapshot(kind)
            status = dict(self._status.get(kind, {}))
            entry = dict(status)
            if isinstance(data, dict):
                roles = data.get("roles")
                teams = data.get("teams")
                if isinstance(roles, list):
                    entry["roles"] = len(roles)
                if isinstance(teams, list):
                    entry["teams"] = len(teams)
            # Convenience for the UI: a short, stable signature of the snapshot.
            entry["signature"] = _signature(data)
            modules[kind] = entry
            if status.get("status") == "degraded":
                degraded = True
        return {
            "status": "degraded" if degraded else "ok",
            "generated_at": _now(),
            "modules": modules,
        }


def _signature(data: Any) -> str:
    """Cheap change fingerprint so callers can avoid needless reloads."""
    if not isinstance(data, dict):
        return ""
    parts: list[str] = []
    for key in ("roles", "teams"):
        items = data.get(key)
        if isinstance(items, list):
            names = sorted(str(item.get("name") or "") for item in items if isinstance(item, dict))
            parts.append(f"{key}:" + ",".join(names))
    return "|".join(parts)


registry = CapabilityRegistry()
