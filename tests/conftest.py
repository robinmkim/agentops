from __future__ import annotations

import pytest

from agentops.config import Settings
from agentops.db import Database
from agentops.providers.base import Draft, Plan, Review, Subtask, Usage
from agentops.service import Service


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(llm_provider="offline", api_key="", sql_timeout_ms=2000)


@pytest.fixture(scope="session")
async def db(settings):
    d = Database(settings, max_size=8)
    await d.open()
    yield d
    await d.close()


@pytest.fixture
async def svc(settings):
    async with Service(settings) as s:
        yield s


class Scripted:
    """A provider that returns the drafts it is given, so tests control every step."""

    name = "scripted"

    def __init__(self, drafts, plan=None, reviews=None):
        self.drafts, self.reviews = list(drafts), list(reviews or [])
        self._plan = plan
        self.requests = []

    async def plan(self, question):
        return self._plan or Plan(subtasks=[Subtask(question=question, search_text=question)], refusal=""), Usage(1, 1, 1)

    async def write_sql(self, req):
        self.requests.append(req)
        d = self.drafts.pop(0) if len(self.drafts) > 1 else self.drafts[0]
        if isinstance(d, Exception):
            raise d
        return Draft(sql=d, note=""), Usage(10, 5, 1)

    async def review(self, question, sql, result):
        r = self.reviews.pop(0) if self.reviews else Review(ok=True, issues=[], lookup_terms=[])
        return r, Usage(2, 1, 1)

    async def close(self):
        pass


@pytest.fixture
def scripted(settings):
    """Build a Service around scripted drafts."""
    def make(*drafts, plan=None, reviews=None, **overrides) -> Service:
        return Service(settings.model_copy(update=overrides), Scripted(drafts, plan, reviews))
    return make
