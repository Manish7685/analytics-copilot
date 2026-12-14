"""S3's confidence score, from signals the released SQL API can give (design §4).

The model is asked three times with the schema's tables in different orders. The score is the share
of the two other answers whose result equals the first one's, lowered when a join does not follow a
key or the wording suggests harder SQL. The escalation threshold is tuned on the dev split.
"""

from __future__ import annotations

import random
import re

from copilot_warehouse.schema import TABLES, Table
from sqlglot import exp

VARIANTS = 3
JOIN_PENALTY = 0.5
HARD_WORDING_PENALTY = 0.1
_HARD = re.compile(
    r"\b(ratio|percent|percentage|share|rank|running|cumulative|previous|growth|median|"
    r"month[- ]over[- ]month|year[- ]over[- ]year)\b",
    re.IGNORECASE,
)


def table_orders(question: str) -> list[tuple[Table, ...]]:
    """The declared order first, then reproducible shuffles of it."""
    orders = [TABLES]
    rng = random.Random(question)  # noqa: S311 (a reproducible shuffle, not security)
    while len(orders) < VARIANTS:
        shuffled = list(TABLES)
        rng.shuffle(shuffled)
        orders.append(tuple(shuffled))
    return orders


def joins_follow_keys(query: exp.Expr) -> bool:
    """Every column-to-column join equality pairs a column with its namesake (all Olist keys do),
    or one zip prefix with another."""
    for join in query.find_all(exp.Join):
        condition = join.args.get("on")
        if condition is None:
            continue
        for eq in condition.find_all(exp.EQ):
            left, right = eq.left, eq.right
            if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
                continue
            a, b = left.name.lower(), right.name.lower()
            if a != b and not (a.endswith("zip_code_prefix") and b.endswith("zip_code_prefix")):
                return False
    return True


def score(question: str, agreements: list[bool], follows_keys: bool) -> float:
    value = sum(agreements) / len(agreements) if agreements else 0.0
    if not follows_keys:
        value *= JOIN_PENALTY
    if _HARD.search(question):
        value -= HARD_WORDING_PENALTY
    return max(0.0, value)
