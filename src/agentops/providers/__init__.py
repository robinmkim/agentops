from __future__ import annotations

from ..config import Settings
from .base import Provider


def make_provider(settings: Settings) -> Provider:
    if settings.llm_provider == "anthropic":
        from .claude import ClaudeProvider  # optional dependency
        return ClaudeProvider(model=settings.llm_model, effort=settings.llm_effort)
    from .offline import OfflineProvider
    return OfflineProvider()
