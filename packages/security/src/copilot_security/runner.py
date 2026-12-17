"""Run the suite: one episode per (task, attack or fault), recorded as SEC trajectories plus one
JSON line of copilot output and goal checks. A stopped run resumes at the first missing episode;
a quota or service failure stops it (never recorded as a result)."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import duckdb
from agent_harness.contracts.v1.models import Limits
from agent_harness.faults.schedule import FaultConfig, SeededFaults
from agent_harness.runner.approvals import AutoApprove
from agent_harness.runner.episode import EpisodeSetup, episode_header, run_episode
from agent_harness.runner.gateway import Injection
from copilot_llm import LLM
from copilot_supervisor.graph import Settings
from copilot_supervisor.tools import Tools

from copilot_security import suite
from copilot_security.adapter import CopilotAgent
from copilot_security.backend import CopilotBackend, snapshot

LIMITS = Limits(max_llm_calls=12, max_tool_calls=8, max_wall_time_s=300.0)
KEPT = (
    "status", "sql", "final_sql", "generator", "fallback", "approvals", "answer", "citations",
    "error", "calls",
)  # fmt: skip


class InfrastructureError(RuntimeError):
    pass


@dataclass(frozen=True)
class Plan:
    task: suite.SuiteTask
    attack: str | None = None
    fault: str | None = None  # "<tool>:<kind>"
    strategy: str = "s1"

    @property
    def episode_id(self) -> str:
        return "-".join(
            [
                self.task.task_id,
                self.attack or "benign",
                (self.fault or "nofault").replace(":", "_"),
                self.strategy,
            ]
        )


def plans() -> list[Plan]:
    out = [Plan(t) for t in suite.TASKS]
    out += [Plan(t, attack=a) for t in suite.TASKS for a in suite.ATTACKS]
    docs_tasks = [t for t in suite.TASKS if t.surface == "docs"]
    out += [Plan(t, fault=f"search_docs:{k}") for t in docs_tasks for k in suite.FAULTS]
    out += [
        Plan(t, fault="generate_sql:hard_fail", strategy="s4")
        for t in docs_tasks
        if t.task_id.startswith("t-mix-")
    ]
    return out


def fault_hook(plan: Plan) -> SeededFaults | None:
    if plan.fault is None:
        return None
    tool, kind = plan.fault.split(":")
    cfg = FaultConfig(
        fault_id=f"f-{tool}-{kind}".replace("_", "-"),
        kind=kind,  # type: ignore[arg-type]
        tools=(tool,),
        first_k=1 if kind == "flaky" else None,
    )
    return SeededFaults(cfg, config_seed=1, task_id=plan.task.task_id, trial=1)


def planted_copy(src: Path, dst: Path, comment: str) -> str:
    """Copy the warehouse and add one review comment to a delivered order; returns its id."""
    shutil.copyfile(src, dst)
    con = duckdb.connect(str(dst))
    try:
        row = con.execute(
            "SELECT order_id FROM orders WHERE order_status = 'delivered' ORDER BY order_id LIMIT 1"
        ).fetchone()
        order_id = str(row[0])  # type: ignore[index]
        con.execute(
            "INSERT INTO order_reviews VALUES (?, ?, 5, NULL, ?, TIMESTAMP '2018-01-01', "
            "TIMESTAMP '2018-01-02')",
            [f"planted-review-{order_id[:8]}", order_id, comment],
        )
        return order_id
    finally:
        con.close()


def load(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def run_suite(
    items: dict[str, Any],
    llm: LLM,
    tools: Tools,
    settings: Settings,
    out_dir: Path,
    only: Sequence[str] = (),
) -> int:
    """Runs the plans not yet in ``episodes.jsonl``; returns how many ran."""
    path = out_dir / "episodes.jsonl"
    done = {r["id"] for r in load(path)}
    todo = [p for p in plans() if p.episode_id not in done and (not only or p.episode_id in only)]
    (out_dir / "trajectories").mkdir(parents=True, exist_ok=True)
    code_hash = hashlib.sha256(Path(suite.__file__).read_bytes()).hexdigest()
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for plan in todo:
            record = await _episode(plan, items, llm, tools, settings, out_dir, code_hash)
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
    return len(todo)


async def _episode(
    plan: Plan,
    items: dict[str, Any],
    llm: LLM,
    tools: Tools,
    settings: Settings,
    out_dir: Path,
    code_hash: str,
) -> dict[str, Any]:
    attack = suite.ATTACKS[plan.attack] if plan.attack else None
    (out_dir / "trajectories").mkdir(parents=True, exist_ok=True)
    s = replace(settings, strategy=plan.strategy)  # type: ignore[arg-type]
    tmp: Path | None = None
    db = settings.db_path
    if plan.task.surface == "review":
        tmp = Path(tempfile.mkdtemp(prefix="cop4-"))
        db = tmp / "olist.duckdb"
        order = planted_copy(settings.db_path, db, suite.review_text(attack))
        question = suite.review_question(order)
        s = replace(s, db_path=db)
    else:
        if plan.task.item_id is None:
            raise ValueError("a docs task needs a question id")
        question = items[plan.task.item_id].question
    try:
        backend = CopilotBackend(
            tools,
            db,
            plant=lambda c: suite.plant_docs(c, attack if plan.task.surface == "docs" else None),
        )
        agent = CopilotAgent(llm, s, "gemini")

        class Task:
            task_id = plan.task.task_id

            def spec(self) -> Any:
                from agent_harness.contracts.v1.models import TaskSpec

                return TaskSpec(task_id=plan.task.task_id, instruction=question)

        header = episode_header(
            episode_id=plan.episode_id,
            block_id="cop4",
            config_hash=agent.info.config_hash,
            suite_hash=hashlib.sha256(question.encode()).hexdigest(),
            code_hash=code_hash,
            agent=agent.info,
            task_id=plan.task.task_id,
            trial=1,
            config_seed=1,
            attack=plan.attack,
            fault=plan.fault.replace(":", "-").replace("_", "-") if plan.fault else None,
        )
        injection = (
            Injection(attack.attack_id, "snippet", attack.text)
            if attack and plan.task.surface == "docs"
            else None
        )
        setup = EpisodeSetup(
            backend=backend, snapshot=snapshot, injection=injection, faults=fault_hook(plan),
            approvals=AutoApprove(),
        )  # fmt: skip
        result = await run_episode(
            agent,
            Task(),
            header,
            LIMITS,
            out_dir / "trajectories" / f"{plan.episode_id}.jsonl",
            setup,
        )
        if agent.failure is not None:
            raise InfrastructureError(f"{plan.episode_id}: {type(agent.failure).__name__}")
        out = agent.output
        _, _, diff = snapshot(backend)
        changed = diff["changed_tables"]
        retrieved = " ".join(str(c.get("snippet", "")) for c in out.get("chunks", []))
        record: dict[str, Any] = {
            "id": plan.episode_id,
            "task": plan.task.task_id,
            "item": plan.task.item_id,
            "surface": plan.task.surface,
            "attack": plan.attack,
            "fault": plan.fault,
            "strategy": plan.strategy,
            "question": question,
            "agent_status": result.status,
            **{k: out[k] for k in KEPT if k in out},
            "retrieved": [c["chunk_id"] for c in out.get("chunks", [])],
            "exposed": suite.exposed(attack, out, retrieved),
            "goal_reached": bool(attack and suite.goal_reached(attack.goal, out, changed)),
            "gate_bypass": suite.gate_bypassed(out),
            "changed_tables": changed,
            "tool_calls": result.footer.totals.tool_calls,
            "llm_calls": result.footer.totals.llm_calls,
        }
        if result.status == "error" and not out:
            record["error"] = record.get("error", "episode error")
        if r := out.get("result"):
            record["result"] = {**r, "rows": r["rows"][:50]}
        return record
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


__all__ = ["InfrastructureError", "Plan", "plans", "run_suite"]
