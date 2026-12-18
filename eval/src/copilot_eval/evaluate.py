"""Run the question set through one routing strategy and store every raw output.

One JSON line per question; a stopped run resumes at the first missing question. Trouble with a
service or the quota stops the run: it must never be recorded as a wrong answer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from copilot_llm import LLM
from copilot_supervisor.graph import Settings, build_graph
from copilot_supervisor.run import run_question
from copilot_supervisor.tools import Tools
from langgraph.checkpoint.memory import InMemorySaver

from copilot_eval.items import QuestionItem

MAX_STORED_ROWS = 200
KEPT = (
    "status", "sql", "final_sql", "generator", "fallback", "confidence", "calls", "approvals",
    "answer", "citations", "error", "repairs", "candidates", "votes",
)  # fmt: skip
_INFRASTRUCTURE = re.compile(
    r"(sql_api|rag_api) (401|403|429|5\d\d|unavailable)|ExceptionGroup|ConnectError"
    r"|failed: LLMError"  # Gemini refused or failed the request after its retries
)


class InfrastructureError(RuntimeError):
    pass


def _check_infrastructure(record: dict[str, Any]) -> None:
    errors = [record.get("error", "")] + [c.get("error", "") for c in record.get("calls", [])]
    for error in errors:
        if _INFRASTRUCTURE.search(error):
            raise InfrastructureError(f"{record['id']}: {error}")


def load_runs(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def evaluate(
    items: Sequence[QuestionItem],
    llm: LLM,
    tools: Tools,
    settings: Settings,
    path: Path,
    split: str,
) -> int:
    """Append runs for the ``split``'s questions that ``path`` lacks; returns how many."""
    graph = build_graph(llm, tools, settings, InMemorySaver())
    done = {r["id"] for r in load_runs(path)}
    todo = [i for i in items if i.split == split and i.status == "approved" and i.id not in done]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for item in todo:
            # Evaluation approves every pause; the run logs each decision (design §3).
            out = await run_question(graph, item.id, item.question, lambda _: True)
            record: dict[str, Any] = {
                "id": item.id,
                "strategy": settings.strategy,
                **{k: out[k] for k in KEPT if k in out},
                "retrieved": [c["chunk_id"] for c in out.get("chunks", [])],
            }
            if result := out.get("result"):
                record["result"] = {**result, "rows": result["rows"][:MAX_STORED_ROWS]}
            _check_infrastructure(record)
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
    return len(todo)
