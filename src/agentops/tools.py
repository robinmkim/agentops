"""The read-only tools the agents may call. Every call is timed, recorded and cached."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from psycopg import sql

from .cache import ToolCache
from .catalog import BY_NAME, SCHEMA, TABLES, card
from .db import Database
from .embeddings import HashingEmbedder, stem, words
from .sqlguard import SafeQuery

MAX_PROFILE_VALUES = 60


@dataclass
class ToolCall:
    tool: str
    args: dict[str, Any]
    ms: float
    cached: bool
    ok: bool


@dataclass
class Tools:
    """One instance per request; the cache may be shared between requests."""

    db: Database
    cache: ToolCache | None
    calls: list[ToolCall] = field(default_factory=list)
    embedder: HashingEmbedder = field(default_factory=HashingEmbedder)

    async def _call(self, tool: str, args: dict[str, Any], fn) -> Any:
        start, cached, ok = time.perf_counter(), False, False
        try:
            if self.cache is None:
                value = await fn()
            else:
                value, cached = await self.cache.get_or_call(f"{tool}:{json.dumps(args, sort_keys=True)}", fn)
            ok = True
            return value
        finally:
            self.calls.append(ToolCall(tool, args, (time.perf_counter() - start) * 1000, cached, ok))

    async def search_schema(self, text: str, k: int) -> list[dict[str, Any]]:
        """Nearest schema cards by cosine distance in pgvector."""
        async def run():
            vec = self.embedder.embed(text)
            _, rows = await self.db.fetch(
                "SELECT table_name, 1 - (embedding <=> %s::vector) FROM rag.schema_docs "
                "WHERE embedder = %s ORDER BY embedding <=> %s::vector LIMIT %s",
                (vec, self.embedder.name, vec, k))
            return [{"table": n, "score": round(float(s), 4)} for n, s in rows]
        return await self._call("search_schema", {"text": text, "k": k}, run)

    async def keyword_schema(self, text: str, k: int) -> list[dict[str, Any]]:
        """Baseline retrieval: count words shared with table and column names."""
        async def run():
            q = {stem(w) for w in words(text)}
            scored = []
            for t in TABLES:
                names = {stem(w) for w in words(" ".join([t.name, *(c.name for c in t.columns)]))}
                scored.append({"table": t.name, "score": len(q & names)})
            return sorted(scored, key=lambda r: -r["score"])[:k]
        return await self._call("keyword_schema", {"text": text, "k": k}, run)

    async def search_values(self, terms: list[str], tables: list[str] | None = None, per_term: int = 3) -> list[dict]:
        """Nearest stored category values for each term, in one round trip."""
        async def run():
            _, rows = await self.db.fetch(
                "SELECT q.i, v.table_name, v.column_name, v.value, v.score "
                "FROM unnest(%s::vector[]) WITH ORDINALITY AS q(e, i), LATERAL ("
                "  SELECT table_name, column_name, value, 1 - (embedding <=> q.e) AS score FROM rag.value_docs "
                "  WHERE %s::text[] IS NULL OR table_name = ANY(%s::text[]) ORDER BY embedding <=> q.e LIMIT %s) AS v",
                ([str(self.embedder.embed(t)) for t in terms], tables, tables, per_term))
            return [{"term": terms[i - 1], "table": t, "column": c, "value": v, "score": round(float(s), 4)}
                    for i, t, c, v, s in rows]
        return await self._call("search_values", {"terms": terms, "tables": tables, "k": per_term}, run)

    async def profile_column(self, table: str, column: str) -> dict[str, Any]:
        """Distinct values of one text column, most frequent first. `complete` is false when cut."""
        t = BY_NAME[table]
        if t.column(column) is None:
            raise KeyError(column)

        async def run():
            col = sql.Identifier(column)
            _, rows = await self.db.fetch(sql.SQL(
                "SELECT {c}, count(*) FROM {t} WHERE {c} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {n}"
            ).format(c=col, t=sql.Identifier(SCHEMA, table), n=sql.Literal(MAX_PROFILE_VALUES + 1)))
            return {"values": [r[0] for r in rows[:MAX_PROFILE_VALUES]], "complete": len(rows) <= MAX_PROFILE_VALUES}
        return await self._call("profile_column", {"table": table, "column": column}, run)

    async def run_sql(self, query: SafeQuery) -> dict[str, Any]:
        return await self._call("run_sql", {"sql": query.sql}, lambda: self.db.run(query))


def cards(names: list[str]) -> str:
    return "\n\n".join(card(BY_NAME[n]) for n in names)
