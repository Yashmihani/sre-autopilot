"""Ollama client: schema-constrained JSON, hard timeout, one repair retry, single-flight."""

import asyncio
import time
from dataclasses import dataclass
from typing import Generic, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    pass


class LLMUnavailable(LLMError):
    """Unreachable, timed out, or the model is missing."""


class LLMInvalidOutput(LLMError):
    """The model answered, but not with valid JSON for the schema."""


@dataclass
class LLMResult(Generic[T]):
    output: T
    model: str
    latency_ms: int
    attempts: int
    tokens: int | None = None


class OllamaClient:
    def __init__(self, *, base_url: str, model: str, timeout_seconds: float, num_ctx: int,
                 keep_alive: str, client: httpx.AsyncClient | None = None) -> None:
        self.model = model
        self._base = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._http = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._sem = asyncio.Semaphore(1)  # one inference at a time on an 8 GB machine

    async def generate(self, schema: type[T], system: str, user: str, *, max_tokens: int = 700) -> LLMResult[T]:
        start = time.monotonic()
        try:
            async with asyncio.timeout(self._timeout):  # includes time spent waiting for the lock
                async with self._sem:
                    output, attempts, tokens = await self._run(schema, system, user, max_tokens)
        except TimeoutError:
            raise LLMUnavailable(f"LLM call timed out after {self._timeout}s") from None
        return LLMResult(output, self.model, int((time.monotonic() - start) * 1000), attempts, tokens)

    async def _run(self, schema: type[T], system: str, user: str, max_tokens: int):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        json_schema = schema.model_json_schema()
        for attempt in (1, 2):
            raw, tokens = await self._chat(messages, json_schema, max_tokens)
            try:
                return schema.model_validate_json(raw), attempt, tokens
            except (ValidationError, ValueError) as exc:
                if attempt == 2:
                    raise LLMInvalidOutput(f"Invalid model output after retry: {str(exc)[:200]}") from None
                messages += [
                    {"role": "assistant", "content": raw[:2000]},
                    {"role": "user", "content": f"That output was invalid ({str(exc)[:300]}). "
                                                "Reply again with only JSON matching the schema."},
                ]
        raise LLMInvalidOutput("unreachable")  # pragma: no cover

    async def _chat(self, messages: list, schema: dict, max_tokens: int) -> tuple[str, int | None]:
        body = {
            "model": self.model, "messages": messages, "stream": False, "format": schema,
            "keep_alive": self._keep_alive,
            "options": {"temperature": 0, "num_ctx": self._num_ctx, "num_predict": max_tokens},
        }
        try:
            r = await self._http.post(f"{self._base}/api/chat", json=body)
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"Ollama unreachable: {exc.__class__.__name__}") from exc
        if r.status_code != 200:
            raise LLMUnavailable(f"Ollama returned {r.status_code}: {r.text[:200]}")
        try:
            data = r.json()
            return data["message"]["content"], data.get("eval_count")
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMInvalidOutput("Unexpected Ollama response shape") from exc

    async def status(self) -> dict:
        try:
            r = await self._http.get(f"{self._base}/api/tags", timeout=3.0)
            r.raise_for_status()
            names = {m.get("name") for m in r.json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            return {"reachable": False, "model": self.model, "model_installed": False}
        installed = self.model in names or f"{self.model}:latest" in names
        return {"reachable": True, "model": self.model, "model_installed": installed}

    async def close(self) -> None:
        await self._http.aclose()