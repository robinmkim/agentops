"""Create schema, roles, rows and the vector index. Safe to run again."""
from __future__ import annotations

import json
import sys

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql

from .catalog import SCHEMA, TABLES, card
from .config import Settings, get_settings
from .embeddings import DIM, HashingEmbedder
from .fixtures import manifest, rows
from .tools import MAX_PROFILE_VALUES

READER = "agentops_reader"


def seed(settings: Settings) -> dict[str, int]:
    password = settings.db_reader_password.get_secret_value()
    if len(password) < 12:
        raise SystemExit("DB_READER_PASSWORD is missing or short; run scripts/setup.sh")
    counts: dict[str, int] = {}
    with psycopg.connect(settings.dsn("owner")) as conn:
        cur = conn.cursor()
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(conn)
        for name in (SCHEMA, "rag"):
            cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        for t in TABLES:
            ident = sql.Identifier(SCHEMA, t.name)
            cols = sql.SQL(", ").join(
                sql.SQL("{} {}{}").format(sql.Identifier(c.name), sql.SQL(c.type),
                                          sql.SQL(" PRIMARY KEY" if c.name == t.primary_key else ""))
                for c in t.columns)
            cur.execute(sql.SQL("CREATE TABLE {} ({})").format(ident, cols))
            cur.execute(sql.SQL("COMMENT ON TABLE {} IS {}").format(ident, sql.Literal(t.description)))
            for c in t.columns:
                cur.execute(sql.SQL("COMMENT ON COLUMN {}.{} IS {}").format(
                    ident, sql.Identifier(c.name), sql.Literal(c.description)))
            n = 0
            with cur.copy(sql.SQL("COPY {} FROM STDIN").format(ident)) as copy:
                for row in rows(t.name):
                    copy.write_row(row)
                    n += 1
            counts[t.name] = n
            if t.date_column:
                cur.execute(sql.SQL("CREATE INDEX ON {} ({})").format(ident, sql.Identifier(t.date_column)))

        cur.execute(sql.SQL(
            "CREATE TABLE rag.schema_docs (table_name text PRIMARY KEY, content text NOT NULL, "
            "embedder text NOT NULL, embedding vector({}) NOT NULL)").format(sql.Literal(DIM)))
        emb = HashingEmbedder()
        for t in TABLES:
            cur.execute("INSERT INTO rag.schema_docs VALUES (%s, %s, %s, %s::vector)",
                        (t.name, card(t), emb.name, emb.embed(card(t))))

        # One vector per stored category value, so "ginkgo" can lead to street_trees.spc_common.
        cur.execute(sql.SQL(
            "CREATE TABLE rag.value_docs (table_name text, column_name text, value text, embedding vector({}) NOT NULL, "
            "PRIMARY KEY (table_name, column_name, value))").format(sql.Literal(DIM)))
        for t in TABLES:
            for c in t.columns:
                if c.type != "text" or c.name == t.primary_key or "zip" in c.name or "boro" in c.name:
                    continue
                values = [r[0] for r in cur.execute(sql.SQL(
                    "SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL ORDER BY 1 LIMIT {n}").format(
                        c=sql.Identifier(c.name), t=sql.Identifier(SCHEMA, t.name),
                        n=sql.Literal(MAX_PROFILE_VALUES + 1))).fetchall()]
                if len(values) <= MAX_PROFILE_VALUES:  # names of single things are not categories
                    cur.executemany("INSERT INTO rag.value_docs VALUES (%s, %s, %s, %s::vector)",
                                    [(t.name, c.name, v, emb.embed(v)) for v in values if len(v) > 2])

        # The reader role is the backstop if SQL validation ever has a hole.
        exists = cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (READER,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        role = sql.Identifier(READER)
        cur.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                            "CONNECTION LIMIT 40 PASSWORD {}").format(role, sql.Literal(password)))
        cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
        cur.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '5s'").format(role))
        cur.execute(sql.SQL("ALTER ROLE {} SET search_path = {}, public").format(role, sql.Identifier(SCHEMA)))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute(sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(sql.Identifier(settings.db_name)))
        for name in (SCHEMA, "rag"):
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(name), role))
            cur.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(name), role))
    with psycopg.connect(settings.dsn("owner"), autocommit=True) as conn:
        conn.execute("ANALYZE")
    return counts


def main() -> None:
    if "--manifest" in sys.argv:
        print(json.dumps(manifest(), indent=2))
        return
    counts = seed(get_settings())
    print(f"Loaded {sum(counts.values())} synthetic rows into {len(counts)} tables")
    for name, n in counts.items():
        print(f"  {name:26} {n}")


if __name__ == "__main__":
    main()
