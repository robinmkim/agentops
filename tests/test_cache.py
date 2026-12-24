import asyncio

import pytest

from agentops.cache import ToolCache


class Counter:
    def __init__(self, value="v", delay=0.0, error=None):
        self.n, self.value, self.delay, self.error = 0, value, delay, error

    async def __call__(self):
        self.n += 1
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.value


async def test_second_call_is_cached():
    c, f = ToolCache(60, 10), Counter()
    assert await c.get_or_call("k", f) == ("v", False)
    assert await c.get_or_call("k", f) == ("v", True)
    assert f.n == 1


async def test_entries_expire():
    now = [0.0]
    c, f = ToolCache(10, 10, clock=lambda: now[0]), Counter()
    await c.get_or_call("k", f)
    now[0] = 10.1
    assert (await c.get_or_call("k", f))[1] is False
    assert f.n == 2


async def test_least_recently_used_goes_first():
    c, f = ToolCache(60, 2), Counter()
    for k in ("a", "b", "a", "c"):
        await c.get_or_call(k, f)
    assert (await c.get_or_call("a", f))[1] is True
    assert (await c.get_or_call("b", f))[1] is False


async def test_concurrent_callers_share_one_call():
    c, f = ToolCache(60, 10), Counter(delay=0.02)
    out = await asyncio.gather(*(c.get_or_call("k", f) for _ in range(20)))
    assert f.n == 1
    assert sum(not cached for _, cached in out) == 1


async def test_failures_are_not_stored():
    c, f = ToolCache(60, 10), Counter(error=RuntimeError("boom"))
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await c.get_or_call("k", f)
    assert f.n == 2


async def test_cancelling_one_waiter_leaves_the_others():
    c, f = ToolCache(60, 10), Counter(delay=0.05)
    first = asyncio.create_task(c.get_or_call("k", f))
    await asyncio.sleep(0.01)
    second = asyncio.create_task(c.get_or_call("k", f))
    await asyncio.sleep(0.01)
    first.cancel()
    assert (await second)[0] == "v"
    assert f.n == 1
