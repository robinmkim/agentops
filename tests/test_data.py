import json
from pathlib import Path

import psycopg
import pytest

from agentops.catalog import TABLES
from agentops.db import QueryFailed
from agentops.fixtures import manifest
from agentops.sqlguard import SafeQuery, validate


def test_fixtures_match_the_checked_in_checksums():
    saved = json.loads((Path(__file__).parent.parent / "data_manifest.json").read_text())
    assert manifest() == saved
    assert len(saved) == 12


async def test_database_has_every_table_and_vector(db):
    _, rows = await db.fetch("SELECT table_name FROM rag.schema_docs")
    assert {r[0] for r in rows} == {t.name for t in TABLES}


# These go straight to the database, past the SQL guard: the role must hold on its own.
@pytest.mark.parametrize("sql", [
    "DELETE FROM nyc.street_trees", "CREATE TABLE nyc.x (a int)", "CREATE TEMP TABLE x (a int)",
    "DROP TABLE nyc.street_trees", "INSERT INTO rag.schema_docs SELECT * FROM rag.schema_docs",
    "SELECT passwd FROM pg_shadow", "SELECT pg_read_file('/etc/passwd')", "SET ROLE agentops_owner",
    "COPY nyc.street_trees TO PROGRAM 'true'",
])
async def test_reader_role_cannot_write_or_escalate(db, sql):
    with pytest.raises(QueryFailed) as e:
        await db.fetch(sql)
    assert e.value.kind == "sql"


async def test_reader_role_cannot_write_even_when_it_turns_read_only_off(settings):
    async with await psycopg.AsyncConnection.connect(settings.dsn("reader")) as conn:
        await conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE")
        await conn.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            await conn.execute("DELETE FROM nyc.street_trees")


async def test_slow_query_is_stopped_by_the_server(settings):
    from agentops.db import Database
    d = Database(settings.model_copy(update={"sql_timeout_ms": 100}), max_size=1)
    await d.open()
    try:
        with pytest.raises(QueryFailed) as e:
            await d.fetch("SELECT pg_sleep(5)")
        assert e.value.kind == "timeout"
        assert (await d.fetch("SELECT 1"))[1] == [(1,)]  # the connection is still usable
    finally:
        await d.close()


async def test_large_results_are_cut_and_flagged(db):
    out = await db.run(validate("SELECT tree_id FROM street_trees", db.settings.sql_max_rows))
    assert len(out["rows"]) == db.settings.sql_max_rows
    assert out["truncated"] is True


async def test_run_needs_a_validated_query(db):
    with pytest.raises(TypeError):
        await db.run("SELECT 1")
    assert (await db.run(SafeQuery("SELECT 1 AS a", [])))["rows"] == [[1]]
