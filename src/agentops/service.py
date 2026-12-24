from __future__ import annotations

import asyncio

from .cache import ToolCache
from .config import Settings
from .db import Database
from .graph import ENHANCED, Mode, Run
from .providers import make_provider
from .providers.base import Provider


class Service:
    """Long-lived resources shared by requests: pool, cache, provider and a concurrency limit."""

    def __init__(self, settings: Settings, provider: Provider | None = None):
        self.settings = settings
        self.db = Database(settings)
        self.provider = provider or make_provider(settings)
        self.cache = ToolCache(settings.cache_ttl_s, settings.cache_max_entries)
        self._slots = asyncio.Semaphore(settings.max_concurrent_requests)

    async def __aenter__(self) -> Service:
        await self.db.open()
        return self

    async def __aexit__(self, *_) -> None:
        await self.db.close()
        await self.provider.close()

    async def ask(self, question: str, mode: Mode = ENHANCED) -> dict:
        async with self._slots:
            return await Run(self.settings, self.db, self.provider, self.cache, mode).answer(question)
