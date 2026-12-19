from __future__ import annotations

import csv
import json
import string
from pathlib import Path
from typing import Any

import pytest
from copilot_eval.items import QuestionItem
from copilot_eval.synth import (
    Candidate,
    Guard,
    generate,
    instances,
    jaccard,
    split_and_audit,
    trigrams,
)
from copilot_eval.templates import SLOTS, TEMPLATES, Template

DELIVERED = "SELECT COUNT(*) FROM orders WHERE order_status = 'delivered'"
EVAL = QuestionItem(
    id="test-dat-001",
    split="test",
    category="data",
    question="What is the total freight value of all order items?",
    gold_sql="SELECT sum(freight_value) FROM order_items",
    gold_rows=[[3.0]],
    status="approved",
)


def run(tmp_path: Path, db: Path, candidates: list[Candidate]) -> list[dict[str, Any]]:
    out = tmp_path / "candidates.jsonl"
    generate(db, Guard([EVAL]), out, candidates)
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


def test_every_rule_gives_its_verdict(tmp_path: Path, small_db: Path) -> None:
    cases = [
        ("How many orders were delivered?", DELIVERED, "kept"),
        ("How many orders were delivered?", "SELECT 2", "duplicate"),
        ("What is the total freight value of all order items?", "SELECT 1", "eval_text"),
        ("Which column does not exist here?", "SELECT nope FROM orders", "does_not_run"),
        ("How many orders were lost in transit?", "SELECT 1 WHERE 1 = 0", "empty"),
        ("What do customers pay for freight in total?", EVAL.gold_sql, "eval_answer"),
    ]
    rows = run(tmp_path, small_db, [Candidate("t", q, str(sql)) for q, sql, _ in cases])
    assert [r["verdict"] for r in rows] == [want for *_, want in cases]
    assert rows[3]["detail"]  # the sandbox error is kept for the report
    assert rows[5]["detail"] == "test-dat-001"


def test_every_template_runs_in_the_sandbox(tmp_path: Path, small_db: Path) -> None:
    """Each template, with its first drawn slot values, transpiles and runs (rows may be empty on
    the tiny fixture warehouse, but no query may be rejected or fail)."""
    candidates = [instances([t], per_template=1)[0] for t in TEMPLATES]
    rows = run(tmp_path, small_db, candidates)
    failed = {r["template"]: r["detail"] for r in rows if r["verdict"] == "does_not_run"}
    assert failed == {}


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.name)
def test_templates_use_only_their_declared_slots(template: Template) -> None:
    declared = {key for name in template.slots for key in SLOTS[name][0]}
    for text in (template.sql, *template.questions):
        used = {f for _, f, _, _ in string.Formatter().parse(text) if f}
        assert used <= declared, text
    asked = {f for q in template.questions for _, f, _, _ in string.Formatter().parse(q) if f}
    sql_slots = {f for _, f, _, _ in string.Formatter().parse(template.sql) if f}
    assert sql_slots - {"mm"} <= asked | ({"month_name"} if "mm" in sql_slots else set())
    assert len(template.questions) >= 2
    assert len({t.name for t in TEMPLATES}) == len(TEMPLATES)


def test_instances_are_reproducible_and_cover_every_template() -> None:
    a, b = instances(per_template=3), instances(per_template=3)
    assert [c.question for c in a] == [c.question for c in b]
    assert {c.template for c in a} == {t.name for t in TEMPLATES}
    assert all("{" not in c.question and "{" not in c.sql for c in a)
    per_query: dict[str, int] = {}
    for c in a:
        per_query[c.sql] = per_query.get(c.sql, 0) + 1
    assert min(per_query.values()) >= 2  # every query is asked in at least two phrasings


def test_text_guard_uses_trigram_jaccard() -> None:
    a = trigrams("How many orders were delivered in 2017?")
    assert jaccard(a, a) == 1.0
    assert jaccard(a, trigrams("Which sellers are in Sao Paulo?")) == 0.0
    guard = Guard([EVAL])
    assert guard.text_hit("what is the TOTAL freight value of all order items") == EVAL.id
    assert guard.text_hit("How many sellers are there in each state?") is None


def test_split_keeps_paraphrases_together_and_writes_the_audit(tmp_path: Path) -> None:
    lines = []
    for i in range(30):
        for phrasing in ("How many", "Count the"):
            c = Candidate("t", f"{phrasing} things of kind {i}?", f"SELECT {i}", "kept", 1)
            lines.append(json.dumps(c.__dict__))
    lines.append(json.dumps(Candidate("t", "dropped?", "SELECT 99", "empty").__dict__))
    src = tmp_path / "candidates.jsonl"
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    counts = split_and_audit(src, tmp_path, val_share=0.2, audit_n=5)
    assert counts == {"kept": 60, "train": 48, "val": 12, "audit": 5}

    def load(name: str) -> list[dict[str, Any]]:
        text = (tmp_path / f"{name}.jsonl").read_text(encoding="utf-8")
        return [json.loads(x) for x in text.splitlines()]

    train, val = load("train"), load("val")
    assert not {r["sql"] for r in train} & {r["sql"] for r in val}
    assert {"id", "schema_ddl", "question", "sql", "template"} <= set(train[0])
    assert "CREATE TABLE orders" in train[0]["schema_ddl"]
    with (tmp_path / "audit.csv").open(encoding="utf-8") as f:
        audit = list(csv.reader(f))
    assert audit[0][:3] == ["n", "question", "sql"] and len(audit) == 6
    assert split_and_audit(src, tmp_path, val_share=0.2, audit_n=5) == counts  # deterministic
    assert load("val") == val
