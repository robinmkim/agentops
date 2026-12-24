"""Allowlist validation for model-written SQL.

The SQL is parsed, checked, then executed from the *re-rendered* syntax tree, so
what runs is what was checked. The reader role, the read-only transaction and the
statement timeout in db.py are independent second lines of defence.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, SqlglotError
from sqlglot.optimizer.qualify import qualify

from .catalog import BY_NAME, SCHEMA, TABLES

MAX_SQL_CHARS = 4_000
MAX_NODES = 600
MAX_TABLE_REFS = 6

_SCHEMA = {SCHEMA: {t.name: {c.name: c.type for c in t.columns} for t in TABLES}}

# Everything not listed is refused, so new PostgreSQL functions stay closed by default.
ALLOWED_FUNCTIONS = {
    "ABS", "AVG", "CAST", "CEIL", "COALESCE", "CONCAT", "COUNT", "DATE", "DATE_PART", "DATE_TRUNC", "DENSE_RANK",
    "EXTRACT", "FLOOR", "GREATEST", "LEAST", "LENGTH", "LOWER", "MAX", "MIN", "NULLIF", "PERCENTILE_CONT",
    "PERCENTILE_DISC", "POWER", "RANK", "ROUND", "ROW_NUMBER", "STDDEV", "STDDEV_SAMP", "SUBSTRING", "SUM", "TO_CHAR",
    "TRIM", "UPPER", "TIMESTAMP_TRUNC", "TIME_TO_STR", "CURRENT_DATE", "ARRAY_AGG", "STRING_AGG", "GROUP_CONCAT",
    "MAKE_DATE", "DATE_FROM_PARTS", "CASE", "IF", "AND", "OR", "XOR", "EXISTS", "LAG", "LEAD",
}
# Casts such as 'x'::regclass look names up in the system catalog.
ALLOWED_CASTS = {"INT", "BIGINT", "SMALLINT", "DECIMAL", "FLOAT", "DOUBLE", "TEXT", "VARCHAR", "DATE", "TIMESTAMP",
                 "INTERVAL", "BOOLEAN"}
FORBIDDEN = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.TruncateTable, exp.Command,
    exp.Copy, exp.Set, exp.Into, exp.Lock, exp.Grant, exp.Transaction, exp.Commit, exp.Rollback, exp.Parameter,
    exp.Placeholder, exp.SessionParameter, exp.Pragma, exp.Describe, exp.Use,
)


class UnsafeSQL(ValueError):
    """The query breaks a safety rule. `code` is stable; the message is for people."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class SafeQuery:
    sql: str
    tables: list[str]
    columns: list[str] = field(default_factory=list)


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).upper()
    return node.sql_name().upper()


def validate(raw: str, max_rows: int = 200) -> SafeQuery:
    if not raw or not raw.strip():
        raise UnsafeSQL("empty", "The query is empty")
    if len(raw) > MAX_SQL_CHARS:
        raise UnsafeSQL("too_long", f"The query is longer than {MAX_SQL_CHARS} characters")
    if "\x00" in raw:
        raise UnsafeSQL("syntax", "The query contains a null byte")
    try:
        statements = [s for s in sqlglot.parse(raw, read="postgres") if s is not None]
    except (SqlglotError, RecursionError) as e:
        raise UnsafeSQL("syntax", f"The query could not be parsed: {str(e).splitlines()[0][:200]}") from None
    if len(statements) != 1:
        raise UnsafeSQL("multiple_statements", "Exactly one statement is allowed")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise UnsafeSQL("not_select", "Only SELECT queries are allowed")

    nodes = list(tree.walk())
    if len(nodes) > MAX_NODES:
        raise UnsafeSQL("too_complex", "The query is too complex")
    for node in nodes:
        if isinstance(node, FORBIDDEN):
            raise UnsafeSQL("forbidden", f"{type(node).__name__} is not allowed")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise UnsafeSQL("forbidden", "Recursive queries are not allowed")
        if isinstance(node, exp.Func) and _function_name(node) not in ALLOWED_FUNCTIONS:
            raise UnsafeSQL("function", f"Function {_function_name(node).lower()} is not allowed")
        if isinstance(node, exp.DataType):
            kind = node.this.name if isinstance(node.this, exp.DType) else str(node.this).upper()
            if kind not in ALLOWED_CASTS:
                raise UnsafeSQL("cast", f"Type {kind.lower()} is not allowed")

    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    # An inner CTE called pg_shadow must not excuse an outer reference to the real pg_shadow.
    if any(c.startswith("pg_") or c in BY_NAME for c in ctes):
        raise UnsafeSQL("table", "A CTE may not reuse a system or table name")
    used: list[str] = []
    refs = 0
    for table in tree.find_all(exp.Table):
        refs += 1
        name = table.name.lower()
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeSQL("table", "Table functions are not allowed")
        if table.catalog or (table.db and table.db.lower() != SCHEMA):
            raise UnsafeSQL("table", f"Schema {table.db or table.catalog} is not allowed")
        if not table.db and name in ctes:
            continue
        if name not in BY_NAME:
            raise UnsafeSQL("table", f"Unknown table {table.name}")
        used.append(name)
        if not table.db:
            table.set("db", exp.to_identifier(SCHEMA))
    if not used:
        raise UnsafeSQL("table", "The query must read from a known table")
    if refs > MAX_TABLE_REFS:
        raise UnsafeSQL("too_complex", f"At most {MAX_TABLE_REFS} table references are allowed")
    for join in tree.find_all(exp.Join):
        if not (join.args.get("on") or join.args.get("using")) and not isinstance(join.this, exp.Subquery):
            raise UnsafeSQL("cross_join", "Every joined table needs a join condition")

    try:
        checked = qualify(tree.copy(), schema=_SCHEMA, dialect="postgres", validate_qualify_columns=True,
                          quote_identifiers=False)
    except (OptimizeError, SqlglotError) as e:
        raise UnsafeSQL("column", str(e).splitlines()[0][:200]) from None

    columns = sorted({c.name for c in checked.find_all(exp.Column)})
    # The cap is applied outside the query, so the model's own LIMIT keeps its meaning.
    # One extra row tells the caller whether the result was cut.
    body = tree.sql(dialect="postgres", comments=False)
    return SafeQuery(f"SELECT * FROM ({body}) AS result LIMIT {int(max_rows) + 1}", sorted(set(used)), columns)
