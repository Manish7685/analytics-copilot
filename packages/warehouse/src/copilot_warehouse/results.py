"""Comparing two result sets (the execution-accuracy rule).

Column names and column order are ignored; a missing or extra column is a mismatch. Rows are
compared as a multiset unless the question asks for an order. Numbers are compared with a small
tolerance.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from typing import Any

REL_TOL = 1e-6
ABS_TOL = 0.005  # money is reported in cents
MAX_ORDERINGS = 5000  # bounds the search when many columns hold the same values


def _same_value(a: Any, b: Any) -> bool:
    numbers = (int, float)
    if isinstance(a, numbers) and isinstance(b, numbers):
        return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
    return bool(a == b)


def _same_row(a: Sequence[Any], b: Sequence[Any]) -> bool:
    return len(a) == len(b) and all(_same_value(x, y) for x, y in zip(a, b, strict=True))


def _sort_key(row: Sequence[Any]) -> tuple[tuple[int, float, str], ...]:
    return tuple(
        (0, float(v), "") if isinstance(v, int | float) else (1, 0.0, repr(v)) for v in row
    )


def _same_rows(
    expected: Sequence[Sequence[Any]], actual: Sequence[Sequence[Any]], ordered: bool
) -> bool:
    if not ordered:
        expected, actual = sorted(expected, key=_sort_key), sorted(actual, key=_sort_key)
    return all(_same_row(a, b) for a, b in zip(expected, actual, strict=True))


def results_match(
    expected: Sequence[Sequence[Any]], actual: Sequence[Sequence[Any]], *, ordered: bool
) -> bool:
    if len(expected) != len(actual):
        return False
    if _same_rows(expected, actual, ordered):
        return True
    if not expected or len({len(row) for row in (*expected, *actual)}) != 1:
        return False
    # Try the column orderings in which every column holds the values of its counterpart.
    columns = range(len(expected[0]))
    candidates = [
        [
            j
            for j in columns
            if _same_rows([[row[i]] for row in expected], [[row[j]] for row in actual], ordered)
        ]
        for i in columns
    ]
    return any(
        len(set(order)) == len(order)
        and _same_rows(expected, [[row[j] for j in order] for row in actual], ordered)
        for order in itertools.islice(itertools.product(*candidates), MAX_ORDERINGS)
    )
