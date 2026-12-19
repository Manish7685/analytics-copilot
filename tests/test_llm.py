from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from copilot_llm import GeminiClient, LLMError, QuotaExceeded
from google.genai import errors


def response(text: str = "ok") -> SimpleNamespace:
    usage = SimpleNamespace(prompt_token_count=7, candidates_token_count=3, thoughts_token_count=2)
    return SimpleNamespace(text=text, usage_metadata=usage)


class FakeModels:
    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def generate_content(self, *, model: str, contents: str, config: Any) -> Any:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def api_error(code: int) -> errors.APIError:
    return errors.APIError(code, {"error": {"message": "echoes the prompt: SECRET"}})


def client(tmp_path: Path, models: FakeModels, **kwargs: Any) -> GeminiClient:
    return GeminiClient(None, cache_dir=tmp_path, models=models, sleep=lambda _: None, **kwargs)


def test_cache_tokens_and_no_second_request(tmp_path: Path) -> None:
    models = FakeModels(response())
    first = client(tmp_path, models).complete("hello")
    again = client(tmp_path, models).complete("hello")
    assert (first.prompt_tokens, first.output_tokens, first.cached) == (7, 5, False)
    assert again.cached and again.text == "ok" and models.calls == 1


def test_samples_are_cached_apart_and_greedy_keys_are_unchanged(tmp_path: Path) -> None:
    models = FakeModels(response("greedy"), response("one"), response("two"))
    llm = client(tmp_path, models)
    request = {"model": llm.model, "system": None, "json": False, "prompt": "q"}
    old_key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    assert llm.complete("q").text == "greedy"
    assert (tmp_path / f"{old_key}.json").is_file()  # runs stored before sampling still replay
    draws = [llm.complete("q", temperature=0.7, sample=i).text for i in (1, 2, 1)]
    assert draws == ["one", "two", "one"] and models.calls == 3


def test_replicates_get_fresh_calls_and_the_default_still_replays(tmp_path: Path) -> None:
    models = FakeModels(response("run 0"), response("run 1"), response("run 2"))
    assert client(tmp_path, models).complete("q").text == "run 0"
    assert client(tmp_path, models, replicate=1).complete("q").text == "run 1"
    assert client(tmp_path, models, replicate=2).complete("q").text == "run 2"
    assert client(tmp_path, models, replicate=1).complete("q").text == "run 1"  # resumes
    assert client(tmp_path, models).complete("q").text == "run 0" and models.calls == 3


def test_retries_then_succeeds_and_counts_every_attempt(tmp_path: Path) -> None:
    models = FakeModels(api_error(429), api_error(503), response())
    assert client(tmp_path, models).complete("q").text == "ok"
    assert '": 3' in (tmp_path / "ledger.json").read_text()


def test_dropped_connections_are_retried_then_reported(tmp_path: Path) -> None:
    dropped = httpx2.RemoteProtocolError("Server disconnected")
    assert client(tmp_path, FakeModels(dropped, response())).complete("q").text == "ok"
    with pytest.raises(LLMError, match="RemoteProtocolError"):
        client(tmp_path, FakeModels(*[dropped] * 4)).complete("another")


def test_non_retryable_error_hides_the_api_message(tmp_path: Path) -> None:
    models = FakeModels(api_error(400))
    with pytest.raises(LLMError, match="status 400") as caught:
        client(tmp_path, models).complete("q")
    assert "SECRET" not in str(caught.value) and caught.value.__cause__ is None


def test_daily_cap_stops_before_sending(tmp_path: Path) -> None:
    models = FakeModels(response(), response())
    llm = client(tmp_path, models, daily_cap=1)
    llm.complete("a")
    with pytest.raises(QuotaExceeded):
        llm.complete("b")
    assert models.calls == 1


def test_missing_key(tmp_path: Path) -> None:
    with pytest.raises(LLMError, match="COP_GEMINI_API_KEY"):
        GeminiClient(None, cache_dir=tmp_path)
