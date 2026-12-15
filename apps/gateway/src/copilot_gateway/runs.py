"""Run questions through the supervisor in the background and report what may be shown.

A run's state lives in the graph's checkpointer under ``<user>:<run id>``, so it survives a restart
and one user cannot reach another's. The run id starts with the strategy, which a resume needs.

Query results are shown only once the run has answered. Until then the state can hold rows that the
approval gate has not cleared (design §3), so no event or snapshot includes them.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from copilot_eval.score import Prices, cost_usd, latency_s
from copilot_llm import QuotaExceeded
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

log = logging.getLogger(__name__)

Graph = CompiledStateGraph[Any, Any, Any, Any]
MAX_ACTIVE = 2  # the small model is CPU-bound
MAX_REMEMBERED = 100
STEP_FIELDS = ("generator", "fallback", "confidence", "final_sql")


class RunError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Run:
    events: list[dict[str, Any]] = field(default_factory=list)
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)
    task: asyncio.Task[None] | None = None
    busy: bool = True  # a graph step is running or about to
    error: str = ""


class RunService:
    def __init__(self, graphs: Mapping[str, Graph]) -> None:
        self.graphs = graphs
        self.runs: dict[str, Run] = {}

    async def close(self) -> None:
        """Stop running tasks before the checkpointer closes; a waiting run stays stored."""
        tasks = [r.task for r in self.runs.values() if r.task and not r.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _config(self, user: str, run_id: str) -> Any:
        return {"configurable": {"thread_id": f"{user}:{run_id}"}}

    def _graph(self, run_id: str) -> Graph:
        graph = self.graphs.get(run_id.split("-", 1)[0])
        if graph is None:
            raise RunError(404, "no such run")
        return graph

    def _check_capacity(self) -> None:
        if sum(r.busy for r in self.runs.values()) >= MAX_ACTIVE:
            raise RunError(429, "the copilot is busy; try again shortly")

    def start(self, user: str, question: str, strategy: str) -> str:
        if strategy not in self.graphs:
            raise RunError(422, "unknown strategy")
        self._check_capacity()
        run_id = f"{strategy}-{uuid.uuid4().hex}"
        finished = [key for key, r in self.runs.items() if not r.busy]
        for key in finished[: max(0, len(self.runs) + 1 - MAX_REMEMBERED)]:
            del self.runs[key]
        run = self.runs[f"{user}:{run_id}"] = Run()
        run.task = asyncio.create_task(self._drive(user, run_id, run, {"question": question}))
        return run_id

    async def approve(self, user: str, run_id: str, approved: bool) -> None:
        graph = self._graph(run_id)
        key = f"{user}:{run_id}"
        run = self.runs.get(key)
        if run is not None and run.busy:
            raise RunError(409, "the run is not waiting for approval")
        self._check_capacity()
        # Claimed before the first await, so a second decision cannot slip in.
        created = run is None
        run = run or Run()
        run.busy = True
        self.runs[key] = run
        snapshot = await graph.aget_state(self._config(user, run_id))
        if not _waiting(snapshot):
            run.busy = False
            if created:
                del self.runs[key]
            if not snapshot.values:
                raise RunError(404, "no such run")
            raise RunError(409, "the run is not waiting for approval")
        run.error = ""
        command: Any = Command(resume={"approved": approved})
        run.task = asyncio.create_task(self._drive(user, run_id, run, command))

    async def _drive(self, user: str, run_id: str, run: Run, payload: Any) -> None:
        graph, config = self._graph(run_id), self._config(user, run_id)
        try:
            async for chunk in graph.astream(payload, config, stream_mode="updates"):
                for node, update in chunk.items():
                    if node != "__interrupt__":
                        await self._emit(run, {"type": "step", "node": node, **_step(update)})
        except QuotaExceeded:
            run.error = "the daily model quota is used up"
        except Exception as e:  # the client gets one safe message, the log gets the type
            log.error("run %s failed: %s", run_id, type(e).__name__)
            run.error = "the run failed"
        run.busy = False
        view = await self.view(user, run_id)
        kind = "approval" if view["status"] == "waiting_approval" else "done"
        await self._emit(run, {"type": kind, "run": view})

    async def _emit(self, run: Run, event: dict[str, Any]) -> None:
        async with run.changed:
            run.events.append({"seq": len(run.events), **event})
            run.changed.notify_all()

    async def view(self, user: str, run_id: str) -> dict[str, Any]:
        """Everything about a run that the user may see now."""
        graph = self._graph(run_id)
        snapshot = await graph.aget_state(self._config(user, run_id))
        run = self.runs.get(f"{user}:{run_id}")
        state: dict[str, Any] = snapshot.values
        if not state and run is None:
            raise RunError(404, "no such run")
        waiting = _waiting(snapshot)
        if run is not None and run.busy:
            status = "running"
        elif run is not None and run.error:
            status = "failed"
        elif waiting:
            status = "waiting_approval"
        else:
            status = state.get("status") or "interrupted"
        record = {"calls": state.get("calls", []), "result": state.get("result")}
        view: dict[str, Any] = {
            "run_id": run_id,
            "status": status,
            "question": state.get("question", ""),
            **{k: state[k] for k in STEP_FIELDS if k in state},
            "approvals": state.get("approvals", []),
            "calls": state.get("calls", []),
            "cost_usd": cost_usd(record, Prices()),
            "latency_s": latency_s(record),
        }
        if error := (run.error if run else "") or state.get("error", ""):
            view["error"] = error
        if waiting:
            view["approval"] = waiting
        if status in ("answered", "clarify", "refused", "withheld"):
            view["answer"] = state.get("answer", "")
        if status == "answered":
            view["result"] = state.get("result")
            cited = set(state.get("citations", []))
            view["citations"] = [c for c in state.get("chunks", []) if c["chunk_id"] in cited]
        return view

    async def events(
        self, user: str, run_id: str, after: int = -1, keepalive_s: float = 15.0
    ) -> AsyncIterator[dict[str, Any] | None]:
        """Events after ``after``, ending when the run stops. None means "still waiting"."""
        view = await self.view(user, run_id)  # also refuses other users' and unknown runs
        run = self.runs.get(f"{user}:{run_id}")
        if run is None:  # from before a restart
            kind = "approval" if view["status"] == "waiting_approval" else "done"
            yield {"seq": 0, "type": kind, "run": view}
            return
        sent = max(after + 1, 0)
        while True:
            while sent < len(run.events):
                yield run.events[sent]
                sent += 1
            if not run.busy and run.events and run.events[-1]["type"] in ("approval", "done"):
                return
            try:
                async with run.changed:
                    await asyncio.wait_for(
                        run.changed.wait_for(_longer_than(run.events, sent)), keepalive_s
                    )
            except TimeoutError:
                yield None


def _longer_than(events: list[dict[str, Any]], count: int) -> Callable[[], bool]:
    return lambda: len(events) > count


def _step(update: Any) -> dict[str, Any]:
    """The parts of a node's update that are safe to show at once: never rows."""
    if not isinstance(update, dict):
        return {}
    out = {k: update[k] for k in STEP_FIELDS if k in update}
    if plan := update.get("plan"):
        out["kind"] = plan["kind"]
    return out


def _waiting(snapshot: Any) -> dict[str, Any] | None:
    for task in snapshot.tasks:
        for interrupted in task.interrupts:
            value: dict[str, Any] = interrupted.value
            return value
    return None
