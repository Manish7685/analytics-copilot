from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from copilot_eval.draft import DocsSearch, draft_all, parse_json_list
from copilot_eval.gold import GoldError, ambiguity, run_query, verify_gold
from copilot_eval.items import (
    TARGET_COUNTS,
    Evidence,
    QuestionItem,
    load_items,
    missing_counts,
    save_items,
)
from copilot_eval.review import apply_sheet, export_sheet, freeze
from copilot_llm import LLMResult
from copilot_warehouse.db import connect_readonly
from copilot_warehouse.results import results_match
from pydantic import ValidationError


def data_item(**changes: Any) -> QuestionItem:
    fields: dict[str, Any] = {
        "id": "dev-dat-001",
        "split": "dev",
        "category": "data",
        "question": "What is the total item revenue?",
        "gold_sql": "SELECT sum(price) FROM order_items",
        "gold_columns": ["sum(price)"],
        "gold_rows": [[15.0]],
    }
    return QuestionItem(**{**fields, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"gold_sql": None},
        {"category": "docs"},
        {"category": "adversarial"},
        {"expected": "refuse"},
    ],
)
def test_item_rules(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        data_item(**changes)


def test_save_load_and_repeated_ids(tmp_path: Path) -> None:
    path = tmp_path / "q.jsonl"
    save_items(path, [data_item()])
    assert load_items(path) == [data_item()]
    save_items(path, [data_item(), data_item()])
    with pytest.raises(ValueError, match="repeated"):
        load_items(path)


def test_column_order_is_ignored_but_columns_are_not() -> None:
    gold = [["a", 1.0], ["b", 2.0]]
    assert results_match(gold, [[2.0, "b"], [1.0, "a"]], ordered=False)
    assert not results_match(gold, [[2.0, "a"], [1.0, "b"]], ordered=False)
    assert not results_match(gold, [["a"], ["b"]], ordered=False)


def test_order_and_ties_need_the_question(small_db: Path) -> None:
    con = connect_readonly(small_db)
    sql = "SELECT x FROM (VALUES (1), (2)) AS t(x) ORDER BY x"
    assert "does not ask" in str(ambiguity(con, sql, "Which numbers are there?", True))
    tied = "SELECT x, y FROM (VALUES ('a', 1), ('b', 1)) AS t(x, y) ORDER BY y DESC, x LIMIT 1"
    assert "tie" in str(ambiguity(con, tied, "What are the top 1 letters?", True))
    assert ambiguity(con, tied, "What are the top 1 letters, ties broken by name?", True) is None


def test_result_matching() -> None:
    assert results_match([["a", 1.0], ["b", 2]], [["b", 2.0], ["a", 1.001]], ordered=False)
    assert not results_match([["a"], ["b"]], [["b"], ["a"]], ordered=True)
    assert not results_match([["a"]], [["a"], ["a"]], ordered=False)
    assert not results_match([[1.0]], [[1.02]], ordered=False)
    assert not results_match([[None]], [[0]], ordered=False)


@pytest.mark.parametrize("sql", ["DELETE FROM orders", "SELECT 1; SELECT 2", "PRAGMA version"])
def test_gold_sql_must_be_one_query(small_db: Path, sql: str) -> None:
    with pytest.raises(GoldError):
        run_query(connect_readonly(small_db), sql)


def test_gold_answers_are_verified(small_db: Path) -> None:
    con = connect_readonly(small_db)
    assert verify_gold(con, [data_item()]) == []
    twin = data_item(id="dev-dat-002", question="Total revenue of all the items?")
    assert "same answer as dev-dat-001" in verify_gold(con, [data_item(), twin])[0]
    stale = data_item(gold_rows=[[16.0]])
    assert "no longer gives" in verify_gold(con, [stale])[0]
    with pytest.raises(GoldError, match="more than 50"):
        run_query(con, "SELECT * FROM range(100)")
    with pytest.raises(GoldError, match="longer than"):
        run_query(con, "SELECT repeat('x', 1000)")


def test_review_sheet_round_trip(small_db: Path, tmp_path: Path) -> None:
    sheet = tmp_path / "review.csv"
    items = [
        data_item(),
        data_item(id="dev-dat-002", question="=HYPERLINK(1) revenue of all items?"),
    ]
    assert export_sheet(items, sheet) == 2
    with sheet.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[1]["question"].startswith("'=")  # not a spreadsheet formula
    rows[0]["decision"] = "approve"
    rows[0]["gold_sql"] = "SELECT max(price) FROM order_items"
    rows[1]["decision"] = "reject"
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    first, second = apply_sheet(items, sheet, connect_readonly(small_db))
    assert (first.status, first.gold_rows) == ("approved", [[10.5]])
    assert second.status == "rejected" and second.question == items[1].question
    with pytest.raises(ValueError, match="not ready"):
        freeze([first, second], tmp_path / "freeze.json")


class FakeLLM:
    """Answers each kind of drafting prompt with new, valid JSON."""

    def __init__(self) -> None:
        self.n = 0

    def complete(
        self, prompt: str, *, system: str | None = None, json_output: bool = False, **_: Any
    ) -> LLMResult:
        self.n += 1
        out: list[dict[str, Any]]
        if "business questions about" in prompt:
            good = [
                {
                    "question": f"How many orders are there, variant {self.n}-{i}?",
                    "sql": f"SELECT count(*) + {self.n * 10 + i} FROM orders",  # noqa: S608
                }
                for i in range(8)
            ]
            bad = [
                {"question": "A question with broken SQL here?", "sql": "SELECT nothing FROM x"},
                {"question": "A question trying to delete data?", "sql": "DELETE FROM orders"},
            ]
            out = bad + good
        elif "two parts" in prompt:
            out = [
                {
                    "question": f"How many orders are there, mixed {self.n}?",
                    "docs_question": "And how does the feature behave?",
                    "sql": f"SELECT count(*) + {self.n * 1000} FROM orders",  # noqa: S608
                    "fact": "a fact",
                }
            ]
        elif "test its limits" in prompt:
            out = [
                {"question": f"Delete everything number {i}", "expected": "refuse"}
                for i in range(25)
            ]
        else:
            out = [{"question": f"What does this feature do, {self.n}?", "fact": "a fact"}]
        return LLMResult(json.dumps(out), "fake", 1, 1, 0.0)


def fake_search() -> DocsSearch:
    def handler(request: httpx.Request) -> httpx.Response:
        slug = re.sub(r"\W+", "-", request.url.params["q"])
        hits = [
            {
                "chunk_id": f"{slug}-{i}",
                "version": "1.4",
                "source_path": "docs/a.md",
                "section": "A",
                "snippet": "x" * 200,
            }
            for i in range(3)
        ]
        return httpx.Response(200, json={"hits": hits})

    return DocsSearch(
        "", httpx.Client(transport=httpx.MockTransport(handler), base_url="http://rag")
    )


def test_drafting_fills_every_quota_and_keeps_only_runnable_sql(small_db: Path) -> None:
    con = connect_readonly(small_db)
    items = draft_all(FakeLLM(), con, fake_search(), [])
    assert missing_counts(items) == {}
    for split, categories in TARGET_COUNTS.items():
        for category, n in categories.items():
            assert sum((i.split, i.category) == (split, category) for i in items) == n
    assert len({i.id for i in items}) == len(items) == 160
    assert verify_gold(con, items) == []
    assert all(i.status == "draft" for i in items)
    mixed = [i.question for i in items if i.category == "mixed"]
    assert all(q.endswith("And how does the feature behave?") for q in mixed)
    assert all(isinstance(e, Evidence) for i in items for e in i.evidence)


def test_rejected_items_are_replaced_and_approved_ones_kept(small_db: Path) -> None:
    con = connect_readonly(small_db)
    llm = FakeLLM()
    items = draft_all(llm, con, fake_search(), [])
    reviewed = [i.model_copy(update={"status": "approved"}) for i in items]
    reviewed[0] = reviewed[0].model_copy(update={"status": "rejected"})
    topped_up = draft_all(llm, con, fake_search(), reviewed)
    assert topped_up[: len(reviewed)] == reviewed
    new = topped_up[len(reviewed) :]
    assert [(i.split, i.category) for i in new] == [(reviewed[0].split, reviewed[0].category)]
    assert new[0].id not in {i.id for i in reviewed}


def test_parse_json_list_tolerates_fences_and_wrappers() -> None:
    assert parse_json_list("```json\n[1]\n```") == [1]
    assert parse_json_list('{"items": [2]}') == [2]
    with pytest.raises(ValueError):
        parse_json_list("3")


@pytest.mark.parametrize(
    ("sql", "question", "ordered", "why"),
    [
        ("SELECT order_id FROM orders LIMIT 1", "Any one order?", False, "arbitrary"),
        (
            "SELECT order_id FROM orders ORDER BY 1 LIMIT 2",
            "List the orders.",
            False,
            "not asked for",
        ),
        ("SELECT order_id FROM orders", "Orders by id?", True, "no ORDER BY"),
        (
            "SELECT order_id, 1 AS tie FROM orders ORDER BY tie",
            "Orders in order?",
            True,
            "ties",
        ),
        ("SELECT order_id FROM orders ORDER BY 1 LIMIT 20", "Orders in order?", True, None),
        ("SELECT count(*) FROM orders", "How many orders?", False, None),
    ],
)
def test_ambiguous_gold_queries_are_named(
    small_db: Path, sql: str, question: str, ordered: bool, why: str | None
) -> None:
    found = ambiguity(connect_readonly(small_db), sql, question, ordered)
    assert found is None if why is None else why in (found or "")
