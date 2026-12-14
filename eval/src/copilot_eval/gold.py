"""Running gold SQL and comparing result sets (the execution-accuracy rule).

Columns are compared by position, not by name. Rows are compared as a multiset unless the question
asks for an order. Numbers are compared with a small tolerance.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import duckdb
import sqlglot
from copilot_warehouse.results import results_match
from sqlglot import exp

from copilot_eval.items import QuestionItem

MAX_GOLD_ROWS = 50  # a gold answer must be small enough to review
MAX_GOLD_CELL_CHARS = 500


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
    values = [[normalise_value(v) for v in row] for row in rows]
    if any(isinstance(v, str) and len(v) > MAX_GOLD_CELL_CHARS for row in values for v in row):
        raise GoldError(f"a value is longer than {MAX_GOLD_CELL_CHARS} characters")
    return columns, values


REPEATS = 5


_ORDER_WORDS = re.compile(
    r"\b(top|order(ed)? by|ordered|sort(ed)?|rank(ed|ing)?|highest|lowest|most|least|shortest|"
    r"longest|descending|ascending|first|best|worst|largest|smallest|in (\w+ )?order|"
    r"chronological(ly)?|alphabetical(ly)?)\b",
    re.IGNORECASE,
)


def asks_for_order(question: str) -> bool:
    return bool(_ORDER_WORDS.search(question))


def _tie_at_cut(con: duckdb.DuckDBPyConnection, query: exp.Expr, count: int) -> bool:
    """Whether the last row kept and the first row cut share the leading ORDER BY value."""
    if not isinstance(query, exp.Select):
        return False
    key = query.args["order"].expressions[0].this
    wider = query.copy().limit(count + 1)
    if isinstance(key, exp.Literal):
        at = int(key.this) - 1
    else:
        names = [s.alias_or_name.lower() for s in query.selects]
        name = key.sql(dialect="duckdb").lower()
        if name in names:
            at = names.index(name)
        else:
            wider = wider.select(exp.alias_(key.copy(), "_cut_key"))
            at = -1
    rows = con.execute(wider.sql(dialect="duckdb")).fetchmany(count + 1)
    return len(rows) > count and bool(rows[count - 1][at] == rows[count][at])


def ambiguity(
    con: duckdb.DuckDBPyConnection, sql: str, question: str, order_matters: bool
) -> str | None:
    """Why a gold query does not have one answer to its question, or None if it does."""
    query = sqlglot.parse_one(sql, read="duckdb")
    order = query.args.get("order")
    for node in query.find_all(exp.Query):
        if node.args.get("limit") and not node.args.get("order"):
            return "LIMIT without ORDER BY returns arbitrary rows"
    if order_matters and order is None:
        return "an order is required but the query has no ORDER BY"
    if order_matters and not asks_for_order(question):
        return "an order is required but the question does not ask for one"
    columns, rows = run_query(con, sql)
    if limit := query.args.get("limit"):
        count = limit.expression.sql()
        # A limit that cuts nothing is harmless; one that may cut must be in the question.
        asked = count == "1" or re.search(rf"\b{re.escape(count)}\b", question)
        if not asked and str(len(rows)) == count:
            return f"LIMIT {count} is not asked for by the question"
        says_ties = re.search(r"\bties?\b", question, re.IGNORECASE)
        cuts = order is not None and count.isdigit() and not says_ties
        if cuts and _tie_at_cut(con, query, int(count)):
            return "the cut falls inside a tie and the question does not say how to break it"
    if order_matters and order is not None:
        names = [c.lower() for c in columns]
        keys = [o.this.alias_or_name.lower() for o in order.expressions]
        if all(k in names for k in keys):
            at = [names.index(k) for k in keys]
            if len({tuple(row[i] for i in at) for row in rows}) < len(rows):
                return "ties in ORDER BY leave the order open"
    for _ in range(REPEATS - 1):
        if not results_match(rows, run_query(con, sql)[1], ordered=order_matters):
            return "the result changes between runs"
    return None


def answer_key(rows: Sequence[Sequence[Any]]) -> str:
    """Two questions with the same key are probably the same question, worded differently."""
    cells = [
        sorted(f"{v:.2f}" if isinstance(v, int | float) else repr(v) for v in row) for row in rows
    ]
    return json.dumps(sorted(cells))


def verify_gold(con: duckdb.DuckDBPyConnection, items: Sequence[QuestionItem]) -> list[str]:
    """Problems with stored gold answers; empty when every gold SQL still gives its answer."""
    problems = []
    seen: dict[str, str] = {}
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
        elif why := ambiguity(con, item.gold_sql, item.question, item.order_matters):
            problems.append(f"{item.id}: {why}")
        elif (other := seen.setdefault(answer_key(rows), item.id)) != item.id:
            problems.append(f"{item.id}: same answer as {other}")
    return problems
