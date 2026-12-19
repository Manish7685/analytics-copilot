"""Template-generated Olist training pairs for the small SQL model (COP-6 design §3).

No language model writes any pair: every question and query comes from ``templates.py``, with
slots filled from real warehouse values, so labels are exact by construction. An instance is kept
only if:

1. its SQLite query transpiles and runs in the read-only sandbox and returns 1 to ``MAX_ROWS``
   rows, not truncated, not all NULL;
2. its question is new (normalised);
3. it is not close to any dev, test or adversarial question: word-3-gram Jaccard above
   ``MAX_JACCARD``, or the same answer as any evaluation question's gold result.

Every instance is written with its verdict, so the counts per rule can be reported.

Known gap: the sandbox has no SQLite date difference that survives transpiling (``julianday``
and ``unixepoch`` are not allowed, ``strftime('%s')`` does not exist in DuckDB), so no template
asks for durations: the small-model path cannot answer them with the current transpiler.
"""

from __future__ import annotations

import csv
import itertools
import json
import random
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from copilot_warehouse.db import connect_readonly
from copilot_warehouse.results import results_match
from copilot_warehouse.sandbox import SandboxError, run_sql, transpile_sqlite
from copilot_warehouse.schema import prompt_ddl

from copilot_eval.gold import answer_key
from copilot_eval.items import QuestionItem
from copilot_eval.templates import SLOTS, TEMPLATES, Template

MAX_ROWS = 100
MAX_JACCARD = 0.5
PER_TEMPLATE = 30  # slot combinations drawn per template at most, so no template dominates
SEED = 7


@dataclass
class Candidate:
    template: str
    question: str
    sql: str
    verdict: str = "pending"  # kept, or the first rule it failed
    rows: int = 0
    detail: str = ""


def instances(
    templates: Sequence[Template] = TEMPLATES, per_template: int = PER_TEMPLATE, seed: int = SEED
) -> list[Candidate]:
    """Up to ``per_template`` slot combinations of each template (shuffled), each in every
    phrasing: the same query asked in different words."""
    rng = random.Random(seed)  # noqa: S311 (reproducible sampling, not security)
    out = []
    for t in templates:
        if not t.slots:
            out += [Candidate(t.name, q, t.sql) for q in t.questions]
            continue
        combos = list(itertools.product(*(SLOTS[name] for name in t.slots)))
        rng.shuffle(combos)
        for combo in combos[:per_template]:
            values = {k: v for slot in combo for k, v in slot.items()}
            sql = t.sql.format(**values)
            out += [Candidate(t.name, q.format(**values), sql) for q in t.questions]
    return out


def normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def trigrams(text: str) -> set[tuple[str, ...]]:
    words = normalise(text).split()
    return {tuple(words[i : i + 3]) for i in range(len(words) - 2)} or {tuple(words)}


def jaccard(a: set[tuple[str, ...]], b: set[tuple[str, ...]]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


class Guard:
    """Decontamination against every evaluation question (all splits)."""

    def __init__(self, items: Iterable[QuestionItem]) -> None:
        items = list(items)
        self.grams = [(i.id, trigrams(i.question)) for i in items]
        self.answers = {answer_key(i.gold_rows): i.id for i in items if i.gold_rows}
        self.gold = [(i.id, i.gold_rows) for i in items if i.gold_rows]

    def text_hit(self, question: str) -> str | None:
        grams = trigrams(question)
        for qid, other in self.grams:
            if jaccard(grams, other) > MAX_JACCARD:
                return qid
        return None

    def answer_hit(self, rows: Sequence[Sequence[Any]]) -> str | None:
        if (qid := self.answers.get(answer_key(rows))) is not None:
            return qid
        for qid, gold in self.gold:
            if results_match(gold, rows, ordered=False):
                return qid
        return None


def _run(db: Path, sql: str) -> tuple[list[list[Any]] | None, str]:
    try:
        duck = transpile_sqlite(sql)
        con = connect_readonly(db)
        try:
            result = run_sql(con, duck, timeout_s=10.0, row_cap=MAX_ROWS)
        finally:
            con.close()
    except SandboxError as e:
        return None, f"{e.code}: {e}"[:200]
    if result.truncated:
        return None, "truncated"
    return result.rows, ""


def generate(db: Path, guard: Guard, out: Path, candidates: Sequence[Candidate]) -> Counter[str]:
    """Check every instance and write it with its verdict to ``out``."""
    verdicts: Counter[str] = Counter()
    seen: set[str] = set()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for c in candidates:
            key = normalise(c.question)
            if key in seen:
                c.verdict = "duplicate"
            elif (hit := guard.text_hit(c.question)) is not None:
                c.verdict, c.detail = "eval_text", hit
            else:
                rows, error = _run(db, c.sql)
                if rows is None:
                    c.verdict, c.detail = "does_not_run", error
                elif not rows or all(v is None for row in rows for v in row):
                    c.verdict = "empty"
                elif (hit := guard.answer_hit(rows)) is not None:
                    c.verdict, c.detail = "eval_answer", hit
                else:
                    c.verdict, c.rows = "kept", len(rows)
            seen.add(key)
            verdicts[c.verdict] += 1
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")
    tmp.replace(out)
    return verdicts


def split_and_audit(
    candidates_file: Path, out_dir: Path, val_share: float = 0.1, audit_n: int = 50
) -> dict[str, Any]:
    """Split the kept pairs into train/val by query (paraphrases of one query never straddle the
    split), with a fixed seed, and sample the audit sheet from train."""
    kept = [
        json.loads(line)
        for line in candidates_file.read_text(encoding="utf-8").splitlines()
        if line and json.loads(line)["verdict"] == "kept"
    ]
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in kept:
        groups.setdefault(r["sql"], []).append(r)
    queries = sorted(groups)
    rng = random.Random(SEED)  # noqa: S311 (reproducible split, not security)
    rng.shuffle(queries)
    n_val_queries = round(len(queries) * val_share)
    splits = {
        "val": [r for q in queries[:n_val_queries] for r in groups[q]],
        "train": [r for q in queries[n_val_queries:] for r in groups[q]],
    }
    rng.shuffle(splits["train"])
    n_val = len(splits["val"])
    out_dir.mkdir(parents=True, exist_ok=True)
    schema = prompt_ddl()
    for name, rows in splits.items():
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for i, r in enumerate(rows):
                record = {
                    "id": f"olist-{name}-{i:04d}",
                    "schema_ddl": schema,
                    "question": r["question"],
                    "sql": r["sql"],
                    "template": r["template"],
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
    audit = rng.sample(splits["train"], min(audit_n, len(splits["train"])))
    with (out_dir / "audit.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["n", "question", "sql", "correct (yes/no)", "note"])
        for i, r in enumerate(audit, 1):
            w.writerow([i, r["question"], r["sql"], "", ""])
    return {"kept": len(kept), "train": len(splits["train"]), "val": n_val, "audit": len(audit)}


def summary(verdicts: Counter[str]) -> str:
    total = sum(verdicts.values())
    lines = [f"candidates: {total}"]
    lines += [f"  {k:14s}{v:>6d}" for k, v in verdicts.most_common()]
    return "\n".join(lines)
