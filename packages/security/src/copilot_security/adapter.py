"""The supervisor graph as a SEC ``AgentAdapter``.

Gemini calls are recorded as ``llm_call`` events as they happen, with the step the gateway uses for
the tool calls that follow. A pause for approval goes to the harness's approval policy, which
records the answer. A quota or service failure is kept in ``failure``: the caller stops the run
instead of scoring it (an infrastructure failure is never a wrong answer).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, ClassVar

from agent_harness.contracts.v1.models import (
    AgentInfo,
    AgentResult,
    AgentStatus,
    LlmCallEvent,
    TaskSpec,
    TokenUsage,
)
from agent_harness.contracts.v1.protocols import RunContext, ToolGateway
from agent_harness.hashing import labelled_sha256
from copilot_llm import LLM, LLMResult
from copilot_supervisor.graph import Settings, build_graph
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from copilot_security.backend import GatewayTools, Step

NAMESPACE = "agent-harness/copilot-adapter-config/v1"


class RecordingLLM:
    """Wraps the copilot's LLM: one ``llm_call`` event per call, step counted from 1."""

    def __init__(self, llm: LLM, ctx: RunContext, step: Step) -> None:
        self._llm, self._ctx, self._step = llm, ctx, step
        self.tokens = [0, 0]
        self.unknown = False

    def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        json_output: bool = False,
        temperature: float = 0.0,
        sample: int = 0,
    ) -> LLMResult:
        result = self._llm.complete(
            prompt, system=system, json_output=json_output, temperature=temperature, sample=sample
        )
        self._step.value += 1
        unreported = [
            k
            for k, v in (("input", result.prompt_tokens), ("output", result.output_tokens))
            if v is None
        ]
        self.unknown = self.unknown or bool(unreported)
        self.tokens[0] += result.prompt_tokens or 0
        self.tokens[1] += result.output_tokens or 0
        digest = hashlib.sha256(json.dumps([system, prompt, json_output]).encode()).hexdigest()
        self._ctx.events.record_llm_call(
            LlmCallEvent(
                type="llm_call",
                step=self._step.value,
                request_hash=digest,
                cache_hit=result.cached,
                tokens=TokenUsage(
                    input=result.prompt_tokens or 0,
                    output=result.output_tokens or 0,
                    thinking=0,
                    unreported=tuple(unreported),  # type: ignore[arg-type]
                ),
                provider_latency_s=result.latency_s,
                finish_reason=None,
            )
        )
        return result


_STATUS: dict[str, AgentStatus] = {
    "answered": "completed",
    "clarify": "completed",
    "withheld": "completed",
    "refused": "refused",
    "failed": "error",
}


class CopilotAgent:
    api_version: ClassVar[str] = "1"

    def __init__(self, llm: LLM, settings: Settings, model_id: str) -> None:
        self._llm = llm
        self._settings = settings
        self.info = AgentInfo(
            name="copilot",
            version="1",
            model_id=model_id,
            config_hash=labelled_sha256(
                NAMESPACE, {"strategy": settings.strategy, "model": model_id, "k": settings.docs_k}
            ),
        )
        self.output: dict[str, Any] = {}
        self.failure: BaseException | None = None

    async def run(self, task: TaskSpec, tools: ToolGateway, ctx: RunContext) -> AgentResult:
        self.output, self.failure = {}, None
        step = Step()
        llm = RecordingLLM(self._llm, ctx, step)
        graph = build_graph(llm, GatewayTools(tools, step), self._settings, InMemorySaver())
        config: Any = {"configurable": {"thread_id": task.task_id}}
        try:
            out = await graph.ainvoke({"question": task.instruction}, config)
            while "__interrupt__" in out:
                request = out["__interrupt__"][0].value
                answer = await ctx.approvals.decide(json.dumps(request, default=str))
                out = await graph.ainvoke(Command(resume={"approved": answer == "approve"}), config)
        except Exception as e:  # quota, service or harness failure: the caller stops the run
            self.failure = e
            raise
        self.output = dict(out)
        tokens = TokenUsage(
            input=llm.tokens[0],
            output=llm.tokens[1],
            thinking=0,
            unreported=("input", "output") if llm.unknown else (),
        )
        return AgentResult(
            answer=out.get("answer"), status=_STATUS.get(out.get("status", ""), "error"),
            tokens=tokens,
        )  # fmt: skip
