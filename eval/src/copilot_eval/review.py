"""The owner's review: export the drafts to a CSV sheet, apply the decisions, freeze the test split.

In the sheet, put ``approve`` or ``reject`` in ``decision``. ``question`` and ``gold_sql`` may be
edited; an edited gold SQL is run again and its stored answer replaced.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import duckdb

from copilot_eval.gold import run_query
from copilot_eval.items import QuestionItem, missing_counts

COLUMNS = (
    "id", "split", "category", "question", "gold_sql", "answer_preview", "expected_behaviour",
    "docs_fact", "docs_quote", "decision", "comment",
)  # fmt: skip
PREVIEW_ROWS = 6


def _preview(item: QuestionItem) -> str:
    if item.gold_rows is None:
        return ""
    lines = [" | ".join(item.gold_columns or [])]
    lines += [" | ".join(str(v) for v in row) for row in item.gold_rows[:PREVIEW_ROWS]]
    if len(item.gold_rows) > PREVIEW_ROWS:
        lines.append(f"... {len(item.gold_rows)} rows in all")
    return "\n".join(lines)


def _safe_cell(text: str) -> str:
    """A spreadsheet must not run a cell as a formula (the text comes from a model)."""
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def export_sheet(items: Sequence[QuestionItem], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = [i for i in items if i.status == "draft"]
    # utf-8-sig so Excel reads the Portuguese names correctly.
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        for i in pending:
            row = {
                "id": i.id,
                "split": i.split,
                "category": i.category,
                "question": i.question,
                "gold_sql": i.gold_sql or "",
                "answer_preview": _preview(i),
                "expected_behaviour": i.expected if i.category == "adversarial" else "",
                "docs_fact": "\n".join(e.fact for e in i.evidence),
                "docs_quote": "\n---\n".join(e.quote for e in i.evidence),
                "decision": "",
                "comment": i.comment,
            }
            writer.writerow({k: _safe_cell(v) for k, v in row.items()})
    return len(pending)


def apply_sheet(
    items: Sequence[QuestionItem], path: Path, con: duckdb.DuckDBPyConnection
) -> list[QuestionItem]:
    """The items with the sheet's decisions and edits. All or nothing: any bad row raises."""
    by_id = {i.id: i for i in items}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            item = by_id[row["id"]]
            decision = row["decision"].strip().lower()
            if decision not in ("", "approve", "reject"):
                raise ValueError(f"{item.id}: decision must be approve, reject or empty")
            changes: dict[str, object] = {"comment": row["comment"].removeprefix("'")}
            if decision:
                changes["status"] = "approved" if decision == "approve" else "rejected"
            question = row["question"].removeprefix("'").strip()
            if question != item.question:
                changes["question"] = question
            sql = row["gold_sql"].removeprefix("'").strip()
            if sql and item.gold_sql and sql != item.gold_sql.strip() and decision != "reject":
                columns, rows = run_query(con, sql)
                changes.update(gold_sql=sql, gold_columns=columns, gold_rows=rows)
            by_id[item.id] = QuestionItem.model_validate({**item.model_dump(), **changes})
    return [by_id[i.id] for i in items]


def test_split_hash(items: Sequence[QuestionItem]) -> str:
    """Hash of what is scored in the approved test split (not comments)."""
    scored = [
        i.model_dump(exclude={"comment", "status"})
        for i in sorted(items, key=lambda i: i.id)
        if i.split == "test" and i.status == "approved"
    ]
    return hashlib.sha256(json.dumps(scored, sort_keys=True).encode()).hexdigest()


def freeze(items: Sequence[QuestionItem], path: Path) -> dict[str, object]:
    """Record the test split's hash once the whole set is reviewed."""
    drafts = [i.id for i in items if i.status == "draft"]
    missing = missing_counts(items)
    if drafts or missing:
        raise ValueError(f"not ready to freeze: {len(drafts)} unreviewed, missing {missing}")
    manifest: dict[str, object] = {
        "test_sha256": test_split_hash(items),
        "test_items": sum(i.split == "test" and i.status == "approved" for i in items),
    }
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest
