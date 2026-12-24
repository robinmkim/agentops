from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg
from pgvector.psycopg import register_vector_async
from psycopg import errors
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from .config import Settings
from .sqlguard import SafeQuery


class QueryFailed(Exception):
    """A query error that is safe to show. `kind`: timeout, sql or unavailable."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v if isinstance(v, (int, float, str, bool, type(None), list)) else str(v)


class Database:
    """Read-only access as `agentops_reader`."""

    def __init__(self, settings: Settings, max_size: int = 10):
        self.settings = settings
        self.pool = AsyncConnectionPool(settings.dsn("reader"), min_size=1, max_size=max_size, open=False,
                                        timeout=5, configure=self._configure)

    @staticmethod
    async def _configure(conn: psycopg.AsyncConnection) -> None:
        await register_vector_async(conn)
        await conn.commit()

    async def open(self) -> None:
        await self.pool.open(wait=True, timeout=10)

    async def close(self) -> None:
        await self.pool.close()

    async def fetch(self, query, params: tuple | None = None) -> tuple[list[str], list[tuple]]:
        """Run one statement in a read-only transaction with a server-side timeout."""
        try:
            async with self.pool.connection() as conn, conn.transaction():
                await conn.execute("SET TRANSACTION READ ONLY")
                await conn.execute(f"SET LOCAL statement_timeout = {int(self.settings.sql_timeout_ms)}")
                cur = await conn.execute(query, params)
                rows = await cur.fetchall()
                return [d.name for d in cur.description or []], rows
        except errors.QueryCanceled:
            raise QueryFailed("timeout", f"The query took longer than {self.settings.sql_timeout_ms} ms") from None
        except (TimeoutError, PoolTimeout, psycopg.OperationalError):
            raise QueryFailed("unavailable", "The database is not available") from None
        except psycopg.Error as e:
            raise QueryFailed("sql", (e.diag.message_primary or type(e).__name__)[:300]) from None

    async def run(self, query: SafeQuery) -> dict[str, Any]:
        """Run a validated query. Only SafeQuery is accepted, so raw text can't get here by accident."""
        if not isinstance(query, SafeQuery):
            raise TypeError("run() needs a SafeQuery from sqlguard.validate()")
        columns, rows = await self.fetch(query.sql)
        cap = self.settings.sql_max_rows
        return {"columns": columns, "rows": [[_plain(v) for v in r] for r in rows[:cap]],
                "truncated": len(rows) > cap}
