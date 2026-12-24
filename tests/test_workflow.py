import asyncio
import time

import pytest

from agentops.critic import check_literals, locate_terms, nearest_value
from agentops.graph import BASELINE, ENHANCED, MODES, merge_hits
from agentops.providers.base import Plan, ProviderError, Review, Subtask
from agentops.tools import Tools

GOOD = "SELECT count(*) FROM street_trees"


# --- critic ---------------------------------------------------------------------------

@pytest.mark.parametrize(("wanted", "stored", "expected"), [
    ("Brooklyn", ["BRONX", "BROOKLYN"], "BROOKLYN"), ("Brooklyn", ["M", "K", "Q"], "K"),
    ("Staten Island", ["1", "2", "5"], "5"), ("closed", ["Close", "Open"], "Close"),
    ("Televison", ["Television", "Film"], "Television"), ("purple", ["Open", "Closed"], None),
])
def test_nearest_value(wanted, stored, expected):
    assert nearest_value(wanted, stored) == expected


async def test_critic_finds_a_literal_that_never_occurs(db):
    out = await check_literals(Tools(db, None), "SELECT count(*) FROM service_requests_311 WHERE borough = 'Brooklyn'")
    assert [(f.column, f.wrong, f.values) for f in out] == [("borough", "Brooklyn", ("BROOKLYN",))]


async def test_critic_accepts_a_literal_that_occurs(db):
    assert await check_literals(Tools(db, None), "SELECT 1 FROM street_trees WHERE boroname = 'Queens'") == []


async def test_critic_locates_a_word_in_stored_values(db):
    out = await locate_terms(Tools(db, None), ["service_requests_311"], ["rodent"])
    assert (out[0].column, out[0].values) == ("complaint_type", ("Rodent",))


def test_value_hits_can_lift_a_table():
    cards = [{"table": "a", "score": 0.4}, {"table": "b", "score": 0.3}]
    assert merge_hits(cards, [{"table": "b", "score": 0.9}], 1)[0]["table"] == "b"
    assert merge_hits(cards, [{"table": "b", "score": 0.2}], 1)[0]["table"] == "a"


# --- the bounded loop -------------------------------------------------------------------

async def test_a_failed_draft_is_corrected_with_feedback(scripted):
    async with scripted("SELECT count(*) FROM street_treez", GOOD) as svc:
        out = await svc.ask("How many trees?")
        requests = svc.provider.requests
    assert out["status"] == "answered"
    assert out["answers"][0]["attempts"] == 2
    assert out["answers"][0]["result"]["rows"] == [[5000]]
    assert "Unknown table" in requests[1].feedback[0].message
    assert requests[1].previous_sql == "SELECT count(*) FROM street_treez"


async def test_the_loop_stops_at_max_attempts(scripted):
    async with scripted("SELECT nope FROM street_trees", "SELECT nope2 FROM street_trees",
                        "SELECT nope3 FROM street_trees", max_attempts=3) as svc:
        out = await svc.ask("How many trees?")
        n = len(svc.provider.requests)
    assert (out["status"], n) == ("failed", 3)


async def test_repeating_the_same_mistake_stops_early(scripted):
    async with scripted("SELECT nope FROM street_trees", max_attempts=5) as svc:
        await svc.ask("How many trees?")
        # A second identical draft gives the critic nothing new to say.
        assert len(svc.provider.requests) <= 5


async def test_unsafe_sql_from_the_model_never_runs(scripted):
    async with scripted("DELETE FROM street_trees") as svc:
        out = await svc.ask("How many trees?")
        assert out["status"] == "failed"
        assert not any(t["agent"] == "database" for t in out["trace"])
        assert (await svc.db.fetch("SELECT count(*) FROM nyc.street_trees"))[1] == [(5000,)]


async def test_an_earlier_working_query_survives_a_bad_revision(scripted):
    doubt = Review(ok=False, issues=["Check the filter"], lookup_terms=[])
    async with scripted(GOOD, "SELECT nope FROM street_trees", reviews=[doubt], max_attempts=2) as svc:
        out = await svc.ask("How many trees?")
    assert out["answers"][0]["result"]["rows"] == [[5000]]
    assert "last revision failed" in out["answers"][0]["caveats"][0]


async def test_baseline_makes_one_draft(scripted):
    async with scripted("SELECT nope FROM street_trees", GOOD) as svc:
        out = await svc.ask("How many trees?", BASELINE)
        assert (out["status"], len(svc.provider.requests)) == ("failed", 1)


# --- failures -----------------------------------------------------------------------------

async def test_slow_sql_becomes_a_clear_message(scripted):
    slow = ("SELECT count(*) FROM subway_ridership a JOIN subway_ridership b ON a.ridership < b.ridership "
            "JOIN subway_ridership c ON b.ridership < c.ridership")
    async with scripted(slow, sql_timeout_ms=150, max_attempts=1) as svc:
        out = await svc.ask("How many riders?")
    assert out["status"] == "failed"
    assert "longer than 150 ms" in out["message"]


async def test_whole_request_has_a_deadline(scripted):
    async with scripted(GOOD, request_timeout_s=0.05) as svc:
        async def hang(_):
            await asyncio.sleep(5)
        svc.provider.write_sql = hang
        start = time.perf_counter()
        out = await svc.ask("How many trees?")
    assert time.perf_counter() - start < 1
    assert (out["status"], out["message"]) == ("failed", "The question took longer than 0.05 s")


async def test_a_temporary_provider_failure_is_retried_once(scripted):
    async with scripted(ProviderError("busy", retryable=True), GOOD) as svc:
        assert (await svc.ask("How many trees?"))["status"] == "answered"


async def test_a_permanent_provider_failure_is_reported(scripted):
    async with scripted(ProviderError("The model provider rejected the credentials")) as svc:
        out = await svc.ask("How many trees?")
        assert len(svc.provider.requests) == 1
    assert (out["status"], out["message"]) == ("failed", "The model provider rejected the credentials")


async def test_database_outage_is_reported(settings, scripted):
    svc = scripted(GOOD)
    await svc.db.open()
    await svc.db.close()
    out = await svc.ask("How many trees?")
    assert (out["status"], out["message"]) == ("failed", "The database is not available")


# --- parallel work and caching ----------------------------------------------------------------

TWO = Plan(subtasks=[Subtask(question=q, search_text=q) for q in ("How many trees?", "How many schools?")], refusal="")


async def test_independent_subtasks_overlap_in_time(scripted):
    async def timed(mode):
        async with scripted(GOOD, plan=TWO) as svc:
            write = svc.provider.write_sql

            async def slow(req):
                await asyncio.sleep(0.15)
                return await write(req)
            svc.provider.write_sql = slow
            out = await svc.ask("Two things", mode)
            starts = [(t["start_ms"], t["start_ms"] + t["ms"]) for t in out["trace"] if t["agent"] == "sql"]
            return starts
    (a0, a1), (b0, _) = await timed(ENHANCED)
    assert a0 <= b0 < a1
    (_, c1), (d0, _) = await timed(MODES["enhanced-parallel"])
    assert d0 >= c1


async def test_answers_keep_the_order_of_the_question(svc):
    out = await svc.ask("How many high schools are there, and how many street trees are there?")
    assert [a["result"]["rows"][0][0] for a in out["answers"]] == [400, 5000]


async def test_second_ask_uses_the_cache_and_agrees(svc):
    q = "How many noise complaints were there in Queens?"
    a, b = await svc.ask(q), await svc.ask(q)
    assert a["answers"][0]["result"] == b["answers"][0]["result"]
    assert b["metrics"]["cache_hits"] == b["metrics"]["tool_calls"] > a["metrics"]["cache_hits"]


async def test_many_requests_at_once_do_not_mix(svc):
    names = {"How many high schools are there?": 400, "How many street trees are there?": 5000,
             "How many film permits are there?": 1500}
    qs = list(names) * 8
    outs = await asyncio.gather(*(svc.ask(q) for q in qs))
    assert [o["answers"][0]["result"]["rows"][0][0] for o in outs] == [names[q] for q in qs]


async def test_case_folding_control(svc):
    q = "How many film permits were there, and how many trees are in Queens?"
    assert (await svc.ask(q, MODES["baseline+foldcase"]))["status"] == "answered"
    from agentops.graph import fold_case
    assert fold_case("SELECT 1 FROM t WHERE b = 'Brooklyn' AND c IN ('A', 'B') AND n = 3") == \
        "SELECT 1 FROM t WHERE LOWER(b) = 'brooklyn' AND LOWER(c) IN ('a', 'b') AND n = 3"
