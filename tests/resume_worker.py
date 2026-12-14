"""One half of the restart test: ``start`` pauses a run for approval, ``resume`` finishes it."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from copilot_supervisor.graph import Settings, build_graph
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from test_supervisor import CONFIG, PLAN, FakeLLM, FakeTools


async def main(step: str, db: Path, state: str) -> None:
    async with AsyncSqliteSaver.from_conn_string(state) as saver:
        llm, tools = FakeLLM({**PLAN, "export": True}), FakeTools()
        graph = build_graph(llm, tools, Settings(db), saver)
        value: Any = {"question": "How many orders are there?"}
        if step == "resume":
            value = Command(resume={"approved": True})
        out = await graph.ainvoke(value, CONFIG)
        if "__interrupt__" in out:
            print("paused")
        else:
            assert not llm.prompts and not tools.calls  # nothing before the gate ran again
            print(out["status"], out["result"]["rows"][0][0])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], Path(sys.argv[2]), sys.argv[3]))
