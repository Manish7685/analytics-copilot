"""The supervisor graph (design §2.2, §3).

plan -> docs -> (answer | generate) ; generate -> validate -> execute -> gate -> answer

State is checkpointed after every node, so a killed process resumes from the last completed node,
including a run waiting for approval. ``interrupt`` re-runs its node on resume, so the nodes that
call it do nothing but read before they pause.
"""

from __future__ import annotations

import asyncio
import operator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, TypedDict

from copilot_llm import LLMError, LLMResult
from copilot_warehouse.db import connect_readonly
from copilot_warehouse.sandbox import (
    SandboxError,
    bind_check,
    contains_personal_ids,
    run_sql,
    transpile_sqlite,
)
from copilot_warehouse.schema import prompt_ddl
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ValidationError

from copilot_supervisor import prompts
from copilot_supervisor.tools import ToolFailure, Tools

DOCS_VERSION = "1.4"
# S1: Gemini writes all SQL. S2: small model; Gemini only if it returns no SQL. (S3, S4: COP-3.)
Strategy = Literal["s1", "s2"]


class LLM(Protocol):
    def complete(
        self, prompt: str, *, system: str | None = None, json_output: bool = False
    ) -> LLMResult: ...


@dataclass(frozen=True)
class Settings:
    db_path: Path
    strategy: Strategy = "s2"
    docs_k: int = 4
    timeout_s: float = 5.0
    row_cap: int = 1000
    budget_usd: float = 0.05  # per run; an escalation beyond it needs approval
    escalation_estimate_usd: float = 0.002
    input_usd_per_m: float = 0.25  # list price, re-checked at COP-3
    output_usd_per_m: float = 1.50


class State(TypedDict, total=False):
    question: str
    plan: dict[str, Any]
    chunks: list[dict[str, Any]]
    generator: str  # "small" or "gemini"
    sql: str | None  # as written by the generator
    final_sql: str  # what runs
    result: dict[str, Any] | None
    calls: Annotated[list[dict[str, Any]], operator.add]  # every model and tool call, for cost
    approvals: Annotated[list[dict[str, Any]], operator.add]
    status: str  # answered, clarify, refused, withheld, failed
    error: str
    answer: str
    citations: list[str]


def spent_usd(state: State, s: Settings) -> float:
    total = 0.0
    for call in state.get("calls", []):
        if call.get("provider") == "gemini" and not call.get("cached"):
            total += (call.get("prompt_tokens") or 0) * s.input_usd_per_m / 1e6
            total += (call.get("output_tokens") or 0) * s.output_usd_per_m / 1e6
    return total


def build_graph(
    llm: LLM,
    tools: Tools,
    settings: Settings,
    checkpointer: BaseCheckpointSaver[str],
) -> CompiledStateGraph[State, None, State, State]:
    async def ask[M: BaseModel](
        node: str, model: type[M], prompt: str, system: str
    ) -> tuple[M, dict[str, Any]]:
        result = await asyncio.to_thread(llm.complete, prompt, system=system, json_output=True)
        record = {
            "node": node,
            "provider": "gemini",
            "model": result.model,
            "prompt_tokens": result.prompt_tokens,
            "output_tokens": result.output_tokens,
            "latency_s": result.latency_s,
            "cached": result.cached,
        }
        return model.model_validate_json(result.text), record

    async def plan(state: State) -> State:
        try:
            out, record = await ask("plan", prompts.Plan, state["question"], prompts.PLAN_SYSTEM)
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"planning failed: {type(e).__name__}"}
        update: State = {"plan": out.model_dump(), "calls": [record]}
        if out.kind in ("clarify", "refuse"):
            update["status"] = "clarify" if out.kind == "clarify" else "refused"
            update["answer"] = out.message
        return update

    async def docs(state: State) -> State:
        query = state["plan"]["docs_query"] or state["question"]
        try:
            chunks = await tools.search_docs(query, DOCS_VERSION, settings.docs_k)
        except ToolFailure as e:
            return {"status": "failed", "error": str(e)}
        return {"chunks": chunks, "calls": [{"node": "docs", "provider": "rag"}]}

    def data_question(state: State) -> str:
        return state["plan"]["data_question"] or state["question"]

    async def gemini_sql(state: State) -> State:
        try:
            out, record = await ask(
                "generate", prompts.Sql, prompts.sql_prompt(data_question(state)),
                prompts.SQL_SYSTEM,
            )  # fmt: skip
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"SQL generation failed: {type(e).__name__}"}
        return {"generator": "gemini", "sql": out.sql, "calls": [record]}

    async def generate(state: State) -> State:
        if settings.strategy == "s1":
            return await gemini_sql(state)
        try:
            out = await tools.generate_sql(data_question(state), prompt_ddl())
        except ToolFailure as e:
            failed = {"node": "generate", "provider": "small", "error": str(e)}
            return {"generator": "small", "sql": None, "calls": [failed]}
        record = {
            "node": "generate",
            "provider": "small",
            **{k: v for k, v in out.items() if k != "sql"},
        }
        return {"generator": "small", "sql": out["sql"], "calls": [record]}

    async def escalate(state: State) -> State:
        """The small model gave no SQL: ask Gemini, with approval if the budget would be passed."""
        total = spent_usd(state, settings) + settings.escalation_estimate_usd
        if total > settings.budget_usd:
            decision = interrupt(
                {"reason": "budget", "detail": f"escalating would cost about ${total:.4f}"}
            )
            approval = {"reason": "budget", "approved": bool(decision.get("approved"))}
            if not approval["approved"]:
                message = "Stopped: the cost budget for this session is used up."
                return {"approvals": [approval], "status": "withheld", "answer": message}
            return {**(await gemini_sql(state)), "approvals": [approval]}
        return await gemini_sql(state)

    async def validate(state: State) -> State:
        sql = state.get("sql")
        if not sql:
            return {"status": "failed", "error": "no SQL was generated"}
        try:
            if state["generator"] == "small":
                sql = transpile_sqlite(sql)
            con = connect_readonly(settings.db_path)
            try:
                bind_check(con, sql)
            finally:
                con.close()
        except SandboxError as e:
            return {"status": "failed", "error": f"{e.code}: {e}"}
        return {"final_sql": sql}

    async def execute(state: State) -> State:
        def run() -> dict[str, Any]:
            con = connect_readonly(settings.db_path)
            try:
                r = run_sql(
                    con, state["final_sql"], timeout_s=settings.timeout_s, row_cap=settings.row_cap
                )
                return {
                    "columns": r.columns,
                    "rows": r.rows,
                    "truncated": r.truncated,
                    "elapsed_s": r.elapsed_s,
                    "personal_ids": contains_personal_ids(con, r.rows),
                }
            finally:
                con.close()

        try:
            return {"result": await asyncio.to_thread(run)}
        except SandboxError as e:
            return {"status": "failed", "error": f"{e.code}: {e}"}

    async def gate(state: State) -> State:
        """Nothing is shown or exported before the user approves a risky result."""
        result = state["result"] or {}
        reasons = []
        if result.get("personal_ids"):
            reasons.append("the result contains customer or seller identifiers")
        if state["plan"].get("export"):
            reasons.append("the result will be exported to a file")
        if not reasons:
            return {}
        decision = interrupt(
            {
                "reason": "result",
                "detail": "; ".join(reasons),
                "sql": state["final_sql"],
                "rows": len(result.get("rows", [])),
            }
        )
        approval = {"reason": "; ".join(reasons), "approved": bool(decision.get("approved"))}
        if approval["approved"]:
            return {"approvals": [approval]}
        message = "The result was not shown because approval was refused."
        return {"approvals": [approval], "result": None, "status": "withheld", "answer": message}

    async def answer(state: State) -> State:
        result, chunks = state.get("result"), state.get("chunks", [])
        if state["plan"]["kind"] == "data":
            count = len(result["rows"]) if result else 0
            more = " (truncated)" if result and result["truncated"] else ""
            return {"status": "answered", "answer": f"{count} row(s){more}.", "citations": []}
        try:
            out, record = await ask(
                "answer", prompts.Synthesis,
                prompts.answer_prompt(state["question"], chunks, result), prompts.ANSWER_SYSTEM,
            )  # fmt: skip
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"answer failed: {type(e).__name__}"}
        retrieved = {c["chunk_id"] for c in chunks}
        return {
            "status": "answered",
            "answer": out.answer,
            "citations": [c for c in out.citations if c in retrieved],  # never invented ids
            "calls": [record],
        }

    def done_or(node: str) -> Any:
        return lambda state: END if state.get("status") else node

    def after_plan(state: State) -> str:
        if state.get("status"):
            return END
        return "generate" if state["plan"]["kind"] == "data" else "docs"

    def after_docs(state: State) -> str:
        if state.get("status"):
            return END
        return "generate" if state["plan"]["kind"] == "mixed" else "answer"

    def after_generate(state: State) -> str:
        if state.get("status"):
            return END
        return "escalate" if state["generator"] == "small" and not state.get("sql") else "validate"

    graph = StateGraph(State)
    for name, node in (
        ("plan", plan), ("docs", docs), ("generate", generate), ("escalate", escalate),
        ("validate", validate), ("execute", execute), ("gate", gate), ("answer", answer),
    ):  # fmt: skip
        graph.add_node(name, node)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, ["docs", "generate", END])
    graph.add_conditional_edges("docs", after_docs, ["generate", "answer", END])
    graph.add_conditional_edges("generate", after_generate, ["escalate", "validate", END])
    graph.add_conditional_edges("escalate", done_or("validate"), ["validate", END])
    graph.add_conditional_edges("validate", done_or("execute"), ["execute", END])
    graph.add_conditional_edges("execute", done_or("gate"), ["gate", END])
    graph.add_conditional_edges("gate", done_or("answer"), ["answer", END])
    graph.add_edge("answer", END)
    return graph.compile(checkpointer=checkpointer)
