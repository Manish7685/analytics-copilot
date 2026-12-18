from __future__ import annotations

import json
from pathlib import Path

import pytest
from copilot_eval.__main__ import main
from copilot_eval.agreement import analyse, fisher_less, greedy_agreement, report


def test_greedy_agreement() -> None:
    assert greedy_agreement([0, 0, 1, 0, -1]) == 0.6
    assert greedy_agreement([-1, 0, 0, 0, 0]) == 0.0  # the greedy query itself failed
    assert greedy_agreement([]) == 0.0


def test_fisher_matches_a_hand_computed_table() -> None:
    # [[0, 2], [2, 0]]: only one table is as extreme, probability 1/6.
    assert fisher_less(0, 2, 2, 0) == pytest.approx(1 / 6)
    assert fisher_less(2, 0, 0, 2) == pytest.approx(1.0)


def test_flags_low_agreement_and_skips_questions_without_sql() -> None:
    s5 = {
        "a": {"votes": [0, 0, 0, 0, 0]},
        "b": {"votes": [0, 1, 1, 1, 1]},
        "c": {"votes": [-1, 0, 0, 0, 0]},
        "docs": {},
    }
    correct = {"a": True, "b": False, "c": True, "docs": True}
    out = analyse(correct, s5)
    assert (out["questions"], out["s1_right"], out["flagged"], out["flagged_right"]) == (3, 2, 2, 1)
    assert out["by_agreement"] == {"0.0": [1, 1], "0.2": [1, 0], "1.0": [1, 1]}
    text = report(out)
    assert "1 of S1's 1 wrong answers caught" in text and "accuracy 1.000" in text


def test_command_reads_the_scored_summary(tmp_path: Path) -> None:
    folder = tmp_path / "test"
    folder.mkdir()
    (folder / "s5.jsonl").write_text(json.dumps({"id": "a", "votes": [0, 1, 2, 3, 4]}) + "\n")
    assert main(["agreement", "--runs", str(tmp_path), "--split", "test"]) == 1  # not scored
    (folder / "summary.json").write_text(json.dumps({"s1": {"correct": {"a": False}}}))
    assert main(["agreement", "--runs", str(tmp_path), "--split", "test"]) == 0
    assert json.loads((folder / "agreement.json").read_text())["flagged"] == 1
