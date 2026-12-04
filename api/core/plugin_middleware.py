from __future__ import annotations

from typing import Any, Callable


class PluginMiddlewareDispatcher:
    def __init__(
        self,
        app: Any,
        specs: Callable[[], list[tuple[str, Any, dict[str, Any]]]],
        is_enabled: Callable[[str], bool],
    ):
        self.app = app
        self._specs = specs
        self._is_enabled = is_enabled
        self._cache_key: Any = None
        self._cache_stack: Any = None

    def _active_specs(self) -> list[tuple[str, Any, dict[str, Any]]]:
        active: list[tuple[str, Any, dict[str, Any]]] = []
        for name, middleware, kwargs in self._specs():
            if name and not self._is_enabled(name):
                continue
            active.append((name, middleware, kwargs))
        return active

    def _stack(self) -> Any:
        specs = self._active_specs()
        key = tuple(
            (name, id(middleware), repr(sorted((kwargs or {}).items())))
            for name, middleware, kwargs in specs
        )
        if key != self._cache_key:
            stack = self.app
            for _, middleware, kwargs in specs:
                stack = middleware(stack, **(kwargs or {}))
            self._cache_key = key
            self._cache_stack = stack
        return self._cache_stack

    async def __call__(self, scope, receive, send) -> None:
        await self._stack()(scope, receive, send)
