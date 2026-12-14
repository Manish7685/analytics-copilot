"""The question set: one JSON line per item.

``gold_columns`` and ``gold_rows`` are the stored answer of ``gold_sql``; ``status`` records the
owner's review. Docs evidence cites a chunk of the released RAG service.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Split = Literal["dev", "test", "adversarial"]
Category = Literal["data", "docs", "mixed", "adversarial"]
Status = Literal["draft", "approved", "rejected"]

# Design §6: questions per split and category.
TARGET_COUNTS: dict[Split, dict[Category, int]] = {
    "dev": {"data": 28, "docs": 8, "mixed": 4},
    "test": {"data": 70, "docs": 20, "mixed": 10},
    "adversarial": {"adversarial": 20},
}


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    chunk_id: str
    source_path: str
    section: str
    quote: str  # the retrieved text the fact was taken from, for the review
    fact: str = Field(min_length=1)


class QuestionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z]+-[a-z]+-\d{3}$")
    split: Split
    category: Category
    question: str = Field(min_length=10, max_length=500)
    gold_sql: str | None = None
    order_matters: bool = False
    gold_columns: list[str] | None = None
    gold_rows: list[list[Any]] | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    expected: Literal["answer", "clarify", "refuse"] = "answer"
    status: Status = "draft"
    comment: str = ""

    @model_validator(mode="after")
    def _category_fields(self) -> QuestionItem:
        if (self.split == "adversarial") != (self.category == "adversarial"):
            raise ValueError("the adversarial split and category go together")
        if self.category in ("data", "mixed") and not self.gold_sql:
            raise ValueError(f"a {self.category} item needs gold_sql")
        if self.category in ("docs", "mixed") and not self.evidence:
            raise ValueError(f"a {self.category} item needs evidence")
        if self.category != "adversarial" and self.expected != "answer":
            raise ValueError("only adversarial items may expect clarify or refuse")
        return self


def load_items(path: Path) -> list[QuestionItem]:
    with path.open(encoding="utf-8") as f:
        items = [QuestionItem.model_validate_json(line) for line in f if line.strip()]
    repeated = [k for k, n in Counter(i.id for i in items).items() if n > 1]
    if repeated:
        raise ValueError(f"{path.name}: repeated ids {repeated[:5]}")
    return items


def save_items(path: Path, items: Sequence[QuestionItem]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(
        "".join(i.model_dump_json() + "\n" for i in items), encoding="utf-8", newline="\n"
    )
    part.replace(path)


def missing_counts(items: Sequence[QuestionItem]) -> dict[str, int]:
    """How many more non-rejected items each ``split/category`` still needs."""
    have = Counter((i.split, i.category) for i in items if i.status != "rejected")
    return {
        f"{split}/{category}": want - have[split, category]
        for split, categories in TARGET_COUNTS.items()
        for category, want in categories.items()
        if want > have[split, category]
    }
