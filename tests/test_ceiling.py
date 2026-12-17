from typing import Any

from copilot_eval.ceiling import oracle_cost, tally


def run(tokens: int) -> dict[str, Any]:
    call = {"provider": "gemini", "prompt_tokens": tokens, "output_tokens": 0}
    return {"calls": [call]}


A = {"x-dat-1": True, "x-dat-2": False, "x-dat-3": True}
B = {"x-dat-1": True, "x-dat-2": True, "x-dat-3": False}


def test_tally_splits_the_questions() -> None:
    row = tally(A, B, "data", "-dat-")
    assert (row.n, row.both, row.only_base, row.only_other, row.neither) == (3, 1, 1, 1, 0)


def test_oracle_takes_the_other_run_only_when_right_and_useful() -> None:
    base = {i: run(1_000_000) for i in A}
    other = {"x-dat-1": run(400_000), "x-dat-2": run(2_000_000), "x-dat-3": run(0)}
    # cheaper and right; dearer but the only right one; cheaper but wrong
    assert oracle_cost(A, B, base, other) == (0.1 + 0.5 + 0.25) / 3
