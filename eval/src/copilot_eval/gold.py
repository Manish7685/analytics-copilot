"""Running gold SQL and comparing result sets (the execution-accuracy rule).

Columns are compared by position, not by name. Rows are compared as a multiset unless the question
asks for an order. Numbers are compared with a small tolerance.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import duckdb
import sqlglot
from copilot_warehouse.results import results_match
from sqlglot import exp

from copilot_eval.items import QuestionItem

MAX_GOLD_ROWS = 50  # a gold answer must be small enough to review


class GoldError(ValueError):
    pass


def normalise_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)


def check_select_only(sql: str) -> None:
    """Gold SQL must be exactly one query. The product sandbox (COP-2) is stricter."""
    statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise GoldError("gold SQL must be a single SELECT query")


def run_query(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[list[str], list[list[Any]]]:
    check_select_only(sql)
    cursor = con.execute(sql)
    columns = [d[0] for d in cursor.description or []]
    rows = cursor.fetchmany(MAX_GOLD_ROWS + 1)
    if len(rows) > MAX_GOLD_ROWS:
        raise GoldError(f"more than {MAX_GOLD_ROWS} rows")
    return columns, [[normalise_value(v) for v in row] for row in rows]


def verify_gold(con: duckdb.DuckDBPyConnection, items: Sequence[QuestionItem]) -> list[str]:
    """Problems with stored gold answers; empty when every gold SQL still gives its answer."""
    problems = []
    for item in items:
        if item.gold_sql is None or item.status == "rejected":
            continue
        try:
            _, rows = run_query(con, item.gold_sql)
        except (GoldError, duckdb.Error, sqlglot.errors.SqlglotError) as e:
            problems.append(f"{item.id}: {type(e).__name__}: {e}")
            continue
        if item.gold_rows is None:
            problems.append(f"{item.id}: no stored gold answer")
        elif not results_match(item.gold_rows, rows, ordered=item.order_matters):
            problems.append(f"{item.id}: gold SQL no longer gives the stored answer")
    return problems
