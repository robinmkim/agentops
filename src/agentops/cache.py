"""TTL + LRU cache for read-only tool calls, with single-flight.

Single-flight matters because subtasks run in parallel: when two ask for the same
tool result at once, one call runs and both wait for it.
"""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any


class ToolCache:
    def __init__(self, ttl_s: float, max_entries: int, clock: Callable[[], float] = time.monotonic):
        self._ttl, self._max, self._clock = ttl_s, max_entries, clock
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._inflight: dict[str, asyncio.Future] = {}

    def clear(self) -> None:
        self._data.clear()

    def __len__(self) -> int:
        return len(self._data)

    async def get_or_call(self, key: str, call: Callable[[], Awaitable[Any]]) -> tuple[Any, bool]:
        """Return (value, was_cached). Failures are never stored."""
        hit = self._data.get(key)
        if hit and hit[0] > self._clock():
            self._data.move_to_end(key)
            return hit[1], True
        self._data.pop(key, None)
        if key in self._inflight:
            # shield: one waiter being cancelled must not cancel the shared call.
            return await asyncio.shield(self._inflight[key]), True

        async def run() -> Any:
            try:
                value = await call()
                self._data[key] = (self._clock() + self._ttl, value)
                while len(self._data) > self._max:
                    self._data.popitem(last=False)
                return value
            finally:
                self._inflight.pop(key, None)

        task = asyncio.ensure_future(run())
        # If every waiter is cancelled nobody reads the exception; mark it as seen.
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        self._inflight[key] = task
        return await asyncio.shield(task), False
