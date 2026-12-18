"""The supervisor graph (design §2.2, §3).

plan -> docs -> (answer | generate) ; generate -> validate -> execute -> gate -> answer
A failure in validate or execute goes to escalate (S3, S4) or repair (S5), then back to validate.

State is checkpointed after every node, so a killed process resumes from the last completed node,
including a run waiting for approval. ``interrupt`` re-runs its node on resume, so the nodes that
call it do nothing but read before they pause.
"""

from __future__ import annotations

import asyncio
import operator
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from copilot_llm import LLM, LLMError, QuotaExceeded
from copilot_warehouse.db import connect_readonly
from copilot_warehouse.results import results_match
from copilot_warehouse.sandbox import (
    QueryResult,
    SandboxError,
    bind_check,
    check_sql,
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
from copilot_supervisor.confidence import joins_follow_keys, score, table_orders
from copilot_supervisor.tools import ToolFailure, Tools

DOCS_VERSION = "1.4"
# S1: Gemini writes all SQL. S2: small model; Gemini only if it returns no SQL at all.
# S3: small model; Gemini when the confidence score is low or the SQL fails.
# S4: small model; Gemini on a validation error, execution error, timeout or empty result.
# S5: Gemini with execution feedback. The greedy query (S1's) plus ``samples - 1`` sampled ones
#     are run; the result most of them agree on wins (execution-guided self-consistency). If none
#     returns rows, the greedy query goes on, and on a validation error, execution error or empty
#     result Gemini gets its SQL and the error back to rewrite it (``repair_attempts`` times).
Strategy = Literal["s1", "s2", "s3", "s4", "s5"]


@dataclass(frozen=True)
class Settings:
    db_path: Path
    strategy: Strategy = "s2"
    docs_k: int = 4
    docs_retries: int = 1  # search is read-only, so a repeat is safe
    timeout_s: float = 5.0
    row_cap: int = 1000
    budget_usd: float = 0.05  # per run; an escalation beyond it needs approval
    escalation_estimate_usd: float = 0.002
    input_usd_per_m: float = 0.25  # list price, re-checked at COP-3
    output_usd_per_m: float = 1.50
    s3_threshold: float = 0.5  # tuned on the dev split
    repair_attempts: int = 1  # S5 only
    samples: int = 5  # S5: queries voted on, the greedy one included (fixed before any run)
    sample_temperature: float = 0.7
    # Data questions: also ask Gemini for a short answer from the approved rows. Off in the
    # evaluation so that every strategy's cost and latency compare like for like.
    summarize_data: bool = False


class State(TypedDict, total=False):
    question: str
    plan: dict[str, Any]
    chunks: list[dict[str, Any]]
    generator: str  # "small" or "gemini"
    sql: str | None  # as written by the generator
    final_sql: str  # what runs
    fallback: str  # why the small model's answer was replaced; empty if it was not
    confidence: float  # S3: agreement score; S5: share of candidates behind the chosen result
    candidates: list[str]  # S5: every query voted on, greedy first
    votes: list[int]  # S5: per candidate, its result group (-1: failed or empty)
    repairs: int  # S5: repairs used so far
    repair_error: str  # S5: why the last SQL failed, while a repair is pending
    result: dict[str, Any] | None
    calls: Annotated[list[dict[str, Any]], operator.add]  # every model and tool call, for cost
    approvals: Annotated[list[dict[str, Any]], operator.add]
    status: str  # answered, clarify, refused, withheld, failed
    error: str
    answer: str
    citations: list[str]


_SQL = re.compile(r"\s*(select|with)\b.*\bfrom\b", re.IGNORECASE | re.DOTALL)


def spent_usd(state: State, s: Settings) -> float:
    total = 0.0
    for call in state.get("calls", []):
        if call.get("provider") == "gemini":  # cached too: a replay must behave the same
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
        node: str, model: type[M], prompt: str, system: str, sample: int = 0
    ) -> tuple[M, dict[str, Any]]:
        result = await asyncio.to_thread(
            llm.complete,
            prompt,
            system=system,
            json_output=True,
            temperature=settings.sample_temperature if sample else 0.0,
            sample=sample,
        )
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
        except QuotaExceeded:
            raise
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"planning failed: {type(e).__name__}"}
        update: State = {"plan": out.model_dump(), "calls": [record]}
        if out.kind in ("clarify", "refuse"):
            update["status"] = "clarify" if out.kind == "clarify" else "refused"
            update["answer"] = out.message
        return update

    async def docs(state: State) -> State:
        query = state["plan"]["docs_query"] or state["question"]
        start = time.perf_counter()
        for attempt in range(1, settings.docs_retries + 2):
            try:
                chunks = await tools.search_docs(query, DOCS_VERSION, settings.docs_k)
                break
            except ToolFailure as e:
                if attempt > settings.docs_retries:
                    return {"status": "failed", "error": str(e)}
        record = {"node": "docs", "provider": "rag", "latency_s": time.perf_counter() - start}
        if attempt > 1:
            record["attempts"] = attempt
        return {"chunks": chunks, "calls": [record]}

    def data_question(state: State) -> str:
        """What the SQL generator is asked: the user's own words. Only a mixed request is cut to
        its data part, and never if the planner wrote SQL there: the generator must write it."""
        part = state["plan"]["data_question"]
        if state["plan"]["kind"] != "mixed" or not part or _SQL.match(part):
            return state["question"]
        return str(part)

    async def gemini_sql(state: State) -> State:
        try:
            out, record = await ask(
                "generate", prompts.Sql, prompts.sql_prompt(data_question(state)),
                prompts.SQL_SYSTEM,
            )  # fmt: skip
        except QuotaExceeded:
            raise
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"SQL generation failed: {type(e).__name__}"}
        return {"generator": "gemini", "sql": out.sql, "calls": [record]}

    async def small_sql(question: str, ddl: str) -> tuple[str | None, dict[str, Any]]:
        record: dict[str, Any] = {"node": "generate", "provider": "small"}
        try:
            out = await tools.generate_sql(question, ddl)
        except ToolFailure as e:
            return None, {**record, "error": str(e)}
        return out["sql"], {**record, **{k: v for k, v in out.items() if k != "sql"}}

    def try_small(sql: str | None) -> QueryResult | None:
        if not sql:
            return None
        try:
            con = connect_readonly(settings.db_path)
            try:
                return run_sql(
                    con,
                    transpile_sqlite(sql),
                    timeout_s=settings.timeout_s,
                    row_cap=settings.row_cap,
                )
            finally:
                con.close()
        except SandboxError:
            return None

    async def confident_sql(state: State) -> State:
        question = data_question(state)
        answers = [await small_sql(question, prompt_ddl(o)) for o in table_orders(question)]
        results = [await asyncio.to_thread(try_small, sql) for sql, _ in answers]
        first = results[0]
        agreements = [
            first is not None
            and other is not None
            and results_match(first.rows, other.rows, ordered=False)
            for other in results[1:]
        ]
        sql = answers[0][0]
        follows = True
        if first is not None and sql:
            follows = joins_follow_keys(check_sql(transpile_sqlite(sql)))
        value = score(question, agreements, follows)
        update: State = {
            "generator": "small",
            "sql": sql,
            "confidence": value,
            "calls": [record for _, record in answers],
        }
        if not sql or value < settings.s3_threshold:
            update["fallback"] = "low_confidence" if sql else "no_sql"
        return update

    def try_gemini(sql: str) -> QueryResult | None:
        try:
            con = connect_readonly(settings.db_path)
            try:
                r = run_sql(con, sql, timeout_s=settings.timeout_s, row_cap=settings.row_cap)
            finally:
                con.close()
        except SandboxError:
            return None
        return r if r.rows else None

    async def voted_sql(state: State) -> State:
        """S5: the result most candidates agree on wins; ties go to the earliest (greedy first)."""
        first = await gemini_sql(state)
        if first.get("status") or settings.samples <= 1:
            return first
        candidates, calls = [first.get("sql") or ""], list(first["calls"])
        prompt = prompts.sql_prompt(data_question(state))
        for i in range(1, settings.samples):
            try:
                out, record = await ask("generate", prompts.Sql, prompt, prompts.SQL_SYSTEM, i)
            except QuotaExceeded:
                raise
            except (LLMError, ValidationError) as e:
                # Usage unknown, so the task's cost is unknown; the evaluation stops on LLMError.
                error = f"SQL sample failed: {type(e).__name__}"
                calls.append({"node": "generate", "provider": "gemini", "error": error})
                continue
            candidates.append(out.sql)
            calls.append({**record, "sample": i})
        results = [await asyncio.to_thread(try_gemini, sql) for sql in candidates]
        votes: list[int] = []
        heads: list[QueryResult] = []  # one result per group
        for r in results:
            if r is None:
                votes.append(-1)
                continue
            group = next(
                (g for g, h in enumerate(heads) if results_match(h.rows, r.rows, ordered=False)),
                len(heads),
            )
            if group == len(heads):
                heads.append(r)
            votes.append(group)
        update: State = {"candidates": candidates, "votes": votes, "calls": calls}
        if not heads:  # nothing ran: the greedy query goes on and may be repaired
            return {**first, **update, "calls": calls}
        sizes = [votes.count(g) for g in range(len(heads))]
        best = max(range(len(heads)), key=lambda g: (sizes[g], -votes.index(g)))
        return {
            **update,
            "generator": "gemini",
            "sql": candidates[votes.index(best)],
            "confidence": sizes[best] / len(candidates),
        }

    async def generate(state: State) -> State:
        if settings.strategy == "s1":
            return await gemini_sql(state)
        if settings.strategy == "s5":
            return await voted_sql(state)
        if settings.strategy == "s3":
            return await confident_sql(state)
        sql, record = await small_sql(data_question(state), prompt_ddl())
        update: State = {"generator": "small", "sql": sql, "calls": [record]}
        if not sql:
            update["fallback"] = "no_sql"
        return update

    def can_repair(state: State) -> bool:
        return (
            settings.strategy == "s5"
            and state.get("generator") == "gemini"
            and state.get("repairs", 0) < settings.repair_attempts
        )

    def fail(state: State, reason: str, message: str) -> State:
        """S3 and S4 give the small model's failures to Gemini; S5 lets Gemini repair its own;
        anything else ends the run."""
        if state["generator"] == "small" and settings.strategy in ("s3", "s4"):
            return {"fallback": reason}
        if can_repair(state):
            return {"repair_error": message}
        return {"status": "failed", "error": message}

    async def repair(state: State) -> State:
        """Gemini sees its failed SQL and the error, and writes the query again (S5)."""
        error = state["repair_error"]
        try:
            out, record = await ask(
                "generate", prompts.Sql,
                prompts.repair_prompt(data_question(state), state.get("sql") or "", error),
                prompts.REPAIR_SYSTEM,
            )  # fmt: skip
        except QuotaExceeded:
            raise
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"SQL repair failed: {type(e).__name__}"}
        record = {**record, "repair_of": state.get("sql"), "repair_error": error}
        return {
            "sql": out.sql,
            "repairs": state.get("repairs", 0) + 1,
            "repair_error": "",
            "calls": [record],
        }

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
            return fail(state, f"invalid:{e.code}", f"{e.code}: {e}")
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
            result = await asyncio.to_thread(run)
        except SandboxError as e:
            return fail(state, f"execution:{e.code}", f"{e.code}: {e}")
        if not result["rows"] and state["generator"] == "small" and settings.strategy == "s4":
            return {"fallback": "empty_result"}
        if not result["rows"] and can_repair(state):
            return {"repair_error": "empty_result: the query ran but returned no rows"}
        return {"result": result}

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
        if state["plan"]["kind"] == "data" and not settings.summarize_data:
            count = len(result["rows"]) if result else 0
            more = " (truncated)" if result and result["truncated"] else ""
            return {"status": "answered", "answer": f"{count} row(s){more}.", "citations": []}
        try:
            out, record = await ask(
                "answer", prompts.Synthesis,
                prompts.answer_prompt(state["question"], chunks, result), prompts.ANSWER_SYSTEM,
            )  # fmt: skip
        except QuotaExceeded:
            raise
        except (LLMError, ValidationError) as e:
            return {"status": "failed", "error": f"answer failed: {type(e).__name__}"}
        retrieved = {c["chunk_id"] for c in chunks}
        return {
            "status": "answered",
            "answer": out.answer,
            "citations": [c for c in out.citations if c in retrieved],  # never invented ids
            "calls": [record],
        }

    def pending_escalation(state: State) -> bool:
        return state.get("generator") == "small" and bool(state.get("fallback"))

    def then(node: str) -> Any:
        def choose(state: State) -> str:
            if state.get("status"):
                return END
            if pending_escalation(state):
                return "escalate"
            return "repair" if state.get("repair_error") else node

        return choose

    def after_plan(state: State) -> str:
        if state.get("status"):
            return END
        return "generate" if state["plan"]["kind"] == "data" else "docs"

    def after_docs(state: State) -> str:
        if state.get("status"):
            return END
        return "generate" if state["plan"]["kind"] == "mixed" else "answer"

    graph = StateGraph(State)
    for name, node in (
        ("plan", plan), ("docs", docs), ("generate", generate), ("escalate", escalate),
        ("validate", validate), ("execute", execute), ("gate", gate), ("answer", answer),
        ("repair", repair),
    ):  # fmt: skip
        graph.add_node(name, node)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, ["docs", "generate", END])
    graph.add_conditional_edges("docs", after_docs, ["generate", "answer", END])
    for source, target in (("generate", "validate"), ("validate", "execute"), ("execute", "gate")):
        graph.add_conditional_edges(source, then(target), ["escalate", "repair", target, END])
    for source in ("escalate", "repair"):
        graph.add_conditional_edges(
            source,
            lambda state: END if state.get("status") else "validate",
            ["validate", END],
        )
    graph.add_conditional_edges(
        "gate", lambda state: END if state.get("status") else "answer", ["answer", END]
    )
    graph.add_edge("answer", END)
    return graph.compile(checkpointer=checkpointer)
