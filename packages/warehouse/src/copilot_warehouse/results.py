"""Comparing two result sets (the execution-accuracy rule).

Columns are compared by position, not by name. Rows are compared as a multiset unless the question
asks for an order. Numbers are compared with a small tolerance.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

REL_TOL = 1e-6
ABS_TOL = 0.005  # money is reported in cents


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


def results_match(
    expected: Sequence[Sequence[Any]], actual: Sequence[Sequence[Any]], *, ordered: bool
) -> bool:
    if len(expected) != len(actual):
        return False
    if not ordered:
        expected, actual = sorted(expected, key=_sort_key), sorted(actual, key=_sort_key)
    return all(_same_row(a, b) for a, b in zip(expected, actual, strict=True))
