"""The read-only SQL sandbox: validate, then execute with limits.

Layers, outermost first: the SQL must parse as one query; it may only name warehouse tables and
its own CTEs; functions come from a known set; DuckDB itself must bind it (so unknown columns are
caught); and it runs on a read-only, no-external-access connection (``db.py``) with a timeout and a
row cap.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

from copilot_warehouse.schema import TABLE_NAMES

MAX_SQL_CHARS = 10_000
MAX_CELL_CHARS = 2_000

# Functions sqlglot does not model itself. Anything else unknown is refused: DuckDB has functions
# that run SQL from a string, read settings or reach outside the database.
ALLOWED_UNKNOWN_FUNCTIONS = frozenset(
    """age century date_part datepart date_sub datesub dayname epoch epoch_ms isodow julian
    last_day make_date make_timestamp monthname quantile_cont quantile_disc mode median
    weekofyear yearweek printf format round_even strip_accents list_value count_if list_sort
    list_contains""".split()  # noqa: SIM905
)
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command,
    exp.Copy, exp.Attach, exp.Detach, exp.Pragma, exp.Set, exp.Into, exp.ReadCSV,
    exp.GenerateSeries,
)  # fmt: skip
_HEX_ID = re.compile(r"[0-9a-f]{32}")


class SandboxError(Exception):
    """``code`` is stable for metrics; the message is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    elapsed_s: float


def transpile_sqlite(sql: str) -> str:
    """The SQL model writes SQLite; turn it into DuckDB (design §5)."""
    try:
        statements = sqlglot.transpile(sql, read="sqlite", write="duckdb")
    except sqlglot.errors.SqlglotError as e:
        raise SandboxError("transpile", "the SQL could not be converted to DuckDB") from e
    if len(statements) != 1:
        raise SandboxError("not_single_statement", "exactly one statement is allowed")
    return statements[0]


def check_sql(sql: str) -> exp.Query:
    """Static checks on DuckDB SQL; returns the parsed query."""
    if len(sql) > MAX_SQL_CHARS:
        raise SandboxError("too_long", f"SQL is longer than {MAX_SQL_CHARS} characters")
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as e:
        raise SandboxError("parse", "the SQL does not parse") from e
    if len(statements) != 1:
        raise SandboxError("not_single_statement", "exactly one statement is allowed")
    query = statements[0]
    if not isinstance(query, exp.Query) or next(query.find_all(*FORBIDDEN_NODES), None):
        raise SandboxError("not_select", "only a read-only SELECT query is allowed")
    ctes = {cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)}
    for table in query.find_all(exp.Table):
        name = table.name.lower()
        if not isinstance(table.this, exp.Identifier) or table.catalog:
            raise SandboxError("table", "table functions and other catalogs are not allowed")
        if table.db.lower() not in ("", "main") or name not in TABLE_NAMES | ctes:
            raise SandboxError("table", f"unknown table: {name[:64]}")
    for function in query.find_all(exp.Anonymous):
        if function.name.lower() not in ALLOWED_UNKNOWN_FUNCTIONS:
            raise SandboxError("function", f"function not allowed: {function.name[:64]}")
    return query


def bind_check(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    """DuckDB plans the query without running it: unknown columns and type errors surface here."""
    check_sql(sql)
    try:
        con.execute(f"EXPLAIN {sql}")
    except duckdb.Error as e:
        raise SandboxError("bind", str(e).split("\n")[0][:300]) from e


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    text = value if isinstance(value, str) else str(value)
    return text[:MAX_CELL_CHARS]


def run_sql(
    con: duckdb.DuckDBPyConnection, sql: str, *, timeout_s: float = 5.0, row_cap: int = 1000
) -> QueryResult:
    """Validate and run. Decimals and dates come back as text or float, ready for JSON."""
    bind_check(con, sql)
    cursor = con.cursor()
    timer = threading.Timer(timeout_s, cursor.interrupt)
    start = time.perf_counter()
    timer.start()
    try:
        cursor.execute(sql)
        columns = [d[0] for d in cursor.description or []]
        rows = cursor.fetchmany(row_cap + 1)
    except duckdb.InterruptException as e:
        raise SandboxError("timeout", f"the query ran longer than {timeout_s:g} s") from e
    except duckdb.OutOfMemoryException as e:
        raise SandboxError("memory", "the query needs more memory than allowed") from e
    except duckdb.Error as e:
        raise SandboxError("execution", str(e).split("\n")[0][:300]) from e
    finally:
        timer.cancel()
        cursor.close()
    return QueryResult(
        columns,
        [
            [_cell(float(v) if type(v).__name__ == "Decimal" else v) for v in r]
            for r in rows[:row_cap]
        ],
        len(rows) > row_cap,
        time.perf_counter() - start,
    )


def contains_personal_ids(con: duckdb.DuckDBPyConnection, rows: Iterable[Iterable[Any]]) -> bool:
    """True if any result cell holds a customer or seller identifier.

    Looking at the values (not the column names) also catches aliases, CTEs and concatenation.
    Hashed or otherwise rewritten identifiers are not detected.
    """
    found = sorted(
        {m for row in rows for v in row if isinstance(v, str) for m in _HEX_ID.findall(v)}
    )
    if not found:
        return False
    row = con.execute(
        "SELECT EXISTS (SELECT 1 FROM customers WHERE list_contains($ids, customer_id) "
        "OR list_contains($ids, customer_unique_id)) "
        "OR EXISTS (SELECT 1 FROM sellers WHERE list_contains($ids, seller_id))",
        {"ids": found},
    ).fetchone()
    return bool(row and row[0])
