"""A small Gemini client: cached, paced to the free-tier limits, with token counts.

Every response is cached on disk by the full request, so a stopped run resumes without spending
quota again and stored results regenerate. A daily ledger (Pacific time, when the quota resets)
stops a run before the daily limit. The API key is never written anywhere.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx2
from google import genai
from google.genai import errors, types

DEFAULT_MODEL = "gemini-3.1-flash-lite"
PACIFIC = ZoneInfo("America/Los_Angeles")
RETRY_CODES = frozenset({429, 500, 502, 503, 504})


class LLMError(RuntimeError):
    pass


class QuotaExceeded(LLMError):
    pass


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    prompt_tokens: int | None  # None when the API does not report it; never guessed
    output_tokens: int | None  # includes thinking tokens, which are billed as output
    latency_s: float
    cached: bool = False


class LLM(Protocol):
    """What the rest of the copilot needs from a language model."""

    def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        json_output: bool = False,
        temperature: float = 0.0,
        sample: int = 0,
    ) -> LLMResult:
        """``sample`` numbers independent draws of the same request at ``temperature`` > 0."""
        ...


class Models(Protocol):
    """The part of ``genai.Client().models`` used here (tests pass a fake)."""

    def generate_content(self, *, model: str, contents: str, config: Any) -> Any: ...


class GeminiClient:
    def __init__(
        self,
        api_key: str | None,
        *,
        cache_dir: Path,
        model: str = DEFAULT_MODEL,
        rpm: int = 13,
        daily_cap: int = 500,
        max_attempts: int = 4,
        models: Models | None = None,
        sleep: Callable[[float], None] = time.sleep,
        replicate: int = 0,
    ) -> None:
        """``replicate`` > 0 gives every request a fresh cache key: an independent repeat run."""
        if models is None:
            if not api_key:
                raise LLMError("no Gemini API key: set COP_GEMINI_API_KEY")
            self._client = genai.Client(api_key=api_key)  # kept: closing it closes .models
            models = self._client.models
        self.model = model
        self.cache_dir = cache_dir
        self.daily_cap = daily_cap
        self.max_attempts = max_attempts
        self.replicate = replicate
        self._models = models
        self._interval = 60.0 / rpm
        self._sleep = sleep
        self._last_call = 0.0

    def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        json_output: bool = False,
        temperature: float = 0.0,
        sample: int = 0,
    ) -> LLMResult:
        request: dict[str, Any] = {
            "model": self.model, "system": system, "json": json_output, "prompt": prompt
        }  # fmt: skip
        if temperature or sample:  # absent at the defaults, so earlier cache entries still match
            request |= {"temperature": temperature, "sample": sample}
        if self.replicate:  # likewise absent by default
            request["replicate"] = self.replicate
        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = self.cache_dir / f"{key}.json"
        if path.is_file():
            stored = json.loads(path.read_text(encoding="utf-8"))
            return LLMResult(**{**stored, "cached": True})
        result = self._call(prompt, system, json_output, temperature)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps(asdict(result)), encoding="utf-8")
        part.replace(path)
        return result

    def _call(
        self, prompt: str, system: str | None, json_output: bool, temperature: float = 0.0
    ) -> LLMResult:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json" if json_output else None,
        )
        for attempt in range(1, self.max_attempts + 1):
            self._count_request()
            wait = self._last_call + self._interval - time.monotonic()
            if wait > 0:
                self._sleep(wait)
            self._last_call = start = time.monotonic()
            try:
                response = self._models.generate_content(
                    model=self.model, contents=prompt, config=config
                )
            except errors.APIError as e:
                if e.code not in RETRY_CODES or attempt == self.max_attempts:
                    # The API's message can echo the request; keep only the code.
                    raise LLMError(f"Gemini request failed with status {e.code}") from None
                self._sleep(min(60.0, 5.0 * 2**attempt))
                continue
            except httpx2.TransportError as e:  # dropped or refused connection, timeout
                if attempt == self.max_attempts:
                    raise LLMError(f"Gemini request failed: {type(e).__name__}") from None
                self._sleep(min(60.0, 5.0 * 2**attempt))
                continue
            if not response.text:
                raise LLMError("Gemini returned no text")
            usage = response.usage_metadata
            out = getattr(usage, "candidates_token_count", None)
            if out is not None:
                out += getattr(usage, "thoughts_token_count", None) or 0
            return LLMResult(
                text=response.text,
                model=self.model,
                prompt_tokens=getattr(usage, "prompt_token_count", None),
                output_tokens=out,
                latency_s=time.monotonic() - start,
            )
        raise LLMError("Gemini request failed")  # max_attempts < 1

    def _count_request(self) -> None:
        """Every attempt counts against the daily limit, including ones that fail."""
        ledger = self.cache_dir / "ledger.json"
        day = dt.datetime.now(PACIFIC).date().isoformat()
        counts: dict[str, int] = (
            json.loads(ledger.read_text(encoding="utf-8")) if ledger.is_file() else {}
        )
        if counts.get(day, 0) >= self.daily_cap:
            raise QuotaExceeded(f"daily cap of {self.daily_cap} requests reached for {day}")
        counts[day] = counts.get(day, 0) + 1
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps(counts), encoding="utf-8")
