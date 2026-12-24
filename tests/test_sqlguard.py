import pytest

from agentops.catalog import TABLES
from agentops.sqlguard import MAX_SQL_CHARS, UnsafeSQL, validate

ALLOWED = [
    "SELECT count(*) FROM street_trees WHERE lower(status) = 'alive'",
    "SELECT borough, count(*) FROM service_requests_311 GROUP BY 1 ORDER BY 2 DESC LIMIT 3",
    "SELECT 100.0 * count(*) FILTER (WHERE status = 'Open') / nullif(count(*), 0) FROM service_requests_311",
    "WITH a AS (SELECT zip_code, count(*) c FROM dob_permits GROUP BY 1) SELECT avg(c) FROM a",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY sale_price) FROM nyc.property_sales",
    "SELECT avg(extract(epoch FROM closed_date - created_date) / 3600) FROM service_requests_311",
    "SELECT zip FROM high_schools UNION SELECT zip FROM hpd_violations",
    "SELECT count(*) FROM restaurant_inspections r JOIN film_permits f ON r.zipcode = f.zipcode",
    "SELECT dba, row_number() OVER (ORDER BY score) FROM restaurant_inspections",
]

REFUSED = [
    ("", "empty"),
    ("SELEC count(*) FROM street_trees", "syntax"),
    ("SELECT 1; DROP TABLE nyc.street_trees", "multiple_statements"),
    ("SELECT count(*) FROM street_trees; --", "multiple_statements"),
    ("DROP TABLE street_trees", "not_select"),
    ("UPDATE street_trees SET status = 'Dead'", "not_select"),
    ("TRUNCATE street_trees", "not_select"),
    ("COPY street_trees TO PROGRAM 'cat > /tmp/x'", "not_select"),
    ("SET ROLE agentops_owner", "not_select"),
    ("DO $$ BEGIN PERFORM 1; END $$", None),
    ("WITH d AS (DELETE FROM street_trees RETURNING *) SELECT * FROM d", "forbidden"),
    ("WITH d AS (INSERT INTO street_trees (tree_id) VALUES (1) RETURNING *) SELECT * FROM d", "forbidden"),
    ("SELECT * INTO copy FROM street_trees", "forbidden"),
    ("SELECT * FROM street_trees FOR UPDATE", "forbidden"),
    ("WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r) SELECT n FROM r", "forbidden"),
    ("SELECT pg_sleep(10) FROM street_trees", "function"),
    ("SELECT pg_read_file('/etc/passwd') FROM street_trees", "function"),
    ("SELECT set_config('statement_timeout', '0', false) FROM street_trees", "function"),
    ("SELECT dblink('host=evil', 'SELECT 1') FROM street_trees", "function"),
    ("SELECT current_user FROM street_trees", "function"),
    ("SELECT version() FROM street_trees", "function"),
    ("SELECT repeat('x', 1000000000) FROM street_trees", "function"),
    ("SELECT * FROM generate_series(1, 1000000000)", None),
    ("SELECT * FROM pg_shadow", "table"),
    ("SELECT * FROM pg_catalog.pg_roles", "table"),
    ("SELECT * FROM information_schema.tables", "table"),
    ("SELECT * FROM rag.schema_docs", "table"),
    ("SELECT * FROM otherdb.nyc.street_trees", "table"),
    ("SELECT (SELECT passwd FROM pg_shadow LIMIT 1) FROM street_trees", "table"),
    ("SELECT status FROM street_trees UNION SELECT passwd FROM pg_shadow", "table"),
    ("SELECT 1", "table"),
    ("SELECT 'pg_shadow'::regclass FROM street_trees", "cast"),
    ("SELECT password FROM street_trees", "column"),
    ("SELECT ctid FROM street_trees", "column"),
    ("SELECT count(*) FROM street_trees a, high_schools b", "cross_join"),
    ("SELECT count(*) FROM street_trees CROSS JOIN high_schools", "cross_join"),
    ("SELECT $1 FROM street_trees", "forbidden"),
    ("SELECT count(*) FROM street_trees WHERE status = '" + "x" * MAX_SQL_CHARS + "'", "too_long"),
    ("SELECT " + "+".join(["1"] * 700) + " FROM street_trees", None),
    ("SELECT " + "(" * 900 + "1" + ")" * 900 + " FROM street_trees", None),
    ("SELECT 1\x00 FROM street_trees", "syntax"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allows_ordinary_analysis(sql):
    assert validate(sql).tables


@pytest.mark.parametrize(("sql", "code"), REFUSED, ids=[r[0][:50] or "empty" for r in REFUSED])
def test_refuses_unsafe_sql(sql, code):
    with pytest.raises(UnsafeSQL) as e:
        validate(sql)
    if code:
        assert e.value.code == code


def test_inner_cte_cannot_hide_an_outer_system_table():
    with pytest.raises(UnsafeSQL):
        validate("SELECT b.* FROM (WITH pg_user AS (SELECT 1 AS x FROM street_trees) SELECT * FROM pg_user) a "
                 "JOIN pg_user b ON true")


def test_comments_are_not_executed():
    assert "/*" not in validate("SELECT count(*) /* ; DROP TABLE x */ FROM street_trees").sql


def test_literals_stay_literals():
    sql = validate("SELECT count(*) FROM restaurant_inspections WHERE dba = 'x''; DROP TABLE y; --'").sql
    assert "'x''; DROP TABLE y; --'" in sql


def test_row_cap_is_outside_the_query():
    assert validate("SELECT dba FROM restaurant_inspections LIMIT 100000", max_rows=50).sql.endswith("LIMIT 51")


def test_every_catalog_column_can_be_selected():
    for t in TABLES:
        assert validate(f"SELECT {', '.join(c.name for c in t.columns)} FROM {t.name}").tables == [t.name]
