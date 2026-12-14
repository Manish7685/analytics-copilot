"""Drive one question through the graph, asking ``approve`` whenever the run pauses."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

Approve = Callable[[dict[str, Any]], bool]


async def run_question(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    thread_id: str,
    question: str | None,
    approve: Approve,
) -> dict[str, Any]:
    """``question=None`` resumes the stored run ``thread_id`` (after a restart, for example)."""
    config: Any = {"configurable": {"thread_id": thread_id}}
    if question is not None:
        out = await graph.ainvoke({"question": question}, config)
    else:
        snapshot = await graph.aget_state(config)
        if not snapshot.values:
            raise ValueError(f"no stored run: {thread_id}")
        waiting = [i.value for task in snapshot.tasks for i in task.interrupts]
        if waiting:
            out = {**snapshot.values, "__interrupt__": snapshot.tasks[0].interrupts}
        elif snapshot.next:  # stopped between nodes: continue from the last checkpoint
            out = await graph.ainvoke(None, config)
        else:
            return dict(snapshot.values)
    while "__interrupt__" in out:
        decision = approve(out["__interrupt__"][0].value)
        out = await graph.ainvoke(Command(resume={"approved": decision}), config)
    return dict(out)
