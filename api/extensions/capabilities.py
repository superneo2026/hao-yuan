# api/extensions/capabilities.py
"""Capability health plane.

Exposes the decoupled health of the role/team definition plane. Consumers (the
AI supervisor, the UI, or scripts) can read this to know whether a snapshot is
fresh or being served from the last known good copy.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter

from configs.configs import prefix
from core.capabilities import registry
from core.harness import harness_instance
from extensions import roles

router = APIRouter(prefix=prefix, tags=["capabilities"])
log = logging.getLogger(__name__)


class _RolesTeamProvider:
    """Compile installed + builtin roles/teams into one snapshot."""

    def snapshot(self) -> dict:
        harness = harness_instance()
        return {
            "roles": roles._builtin_agents(harness) + roles._installed("role"),
            "teams": roles._system_teams() + roles._installed("team"),
        }


registry.register("roles", _RolesTeamProvider())


def _emit(kind: str, status: str, detail: dict) -> None:
    """Broadcast degradation/recovery without ever blocking the registry."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    async def _send() -> None:
        try:
            harness = harness_instance()
            await harness.events.emit(
                "*", f"capability.{status}", {"kind": kind, **detail}, persist=False
            )
        except Exception:  # noqa: BLE001 - telemetry must stay best-effort
            pass

    loop.create_task(_send())


registry.subscribe(_emit)


@router.get("/capabilities/health")
async def health():
    return {"code": 200, "data": registry.health(), "message": ""}
