"""LLM-or-fallback gateway with a circuit breaker. Agents call this, never the client directly."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Generic, TypeVar

from pydantic import BaseModel

from app.ai.llm_client import LLMInvalidOutput, LLMUnavailable, OllamaClient
from app.config import get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@dataclass
class GatewayResult(Generic[T]):
    output: T
    used_fallback: bool
    model: str | None
    latency_ms: int
    fallback_reason: str | None
    attempts: int


class AIGateway:
    def __init__(self, client: OllamaClient | None, *, provider: str = "ollama",
                 breaker_threshold: int = 3, breaker_cooldown: float = 60.0, clock=time.monotonic) -> None:
        self._client = client
        self.provider = provider
        self._threshold = breaker_threshold
        self._cooldown = breaker_cooldown
        self._clock = clock
        self._failures = 0
        self._open_until = 0.0

    @property
    def llm_enabled(self) -> bool:
        return self._client is not None

    def breaker_open(self) -> bool:
        return self._clock() < self._open_until

    def _record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._threshold:  # after the cooldown, a single failure re-opens it
            self._open_until = self._clock() + self._cooldown
            logger.warning("LLM circuit breaker opened", extra={"cooldown_seconds": self._cooldown})

    async def run(self, schema: type[T], system: str, user: str, fallback: Callable[[], T], *,
                  post_validate: Callable[[T], T] | None = None, max_tokens: int = 700) -> GatewayResult[T]:
        start = self._clock()
        reason: str
        if self._client is None:
            reason = "llm_disabled"
        elif self.breaker_open():
            reason = "circuit_open"
        else:
            try:
                res = await self._client.generate(schema, system, user, max_tokens=max_tokens)
                output = post_validate(res.output) if post_validate else res.output
                self._failures = 0
                return GatewayResult(output, False, res.model, res.latency_ms, None, res.attempts)
            except LLMUnavailable as exc:
                self._record_failure()
                reason = f"unavailable: {exc}"
            except LLMInvalidOutput as exc:
                reason = f"invalid_output: {exc}"
            except ValueError as exc:  # includes pydantic ValidationError from post_validate
                reason = f"failed_validation: {exc}"
        output = fallback()
        return GatewayResult(output, True, None, int((self._clock() - start) * 1000), reason[:300], 0)

    async def status(self) -> dict:
        base = {"provider": self.provider, "llm_enabled": self.llm_enabled, "breaker_open": self.breaker_open(),
                "fallback_active": not self.llm_enabled or self.breaker_open()}
        if self._client is not None:
            base.update(await self._client.status())
        return base

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()


@lru_cache
def get_gateway() -> AIGateway:
    s = get_settings()
    if s.llm_provider == "ollama":
        client = OllamaClient(
            base_url=s.ollama_base_url, model=s.ollama_model, timeout_seconds=s.llm_timeout_seconds,
            num_ctx=s.llm_num_ctx, keep_alive=s.llm_keep_alive,
        )
        return AIGateway(client, provider="ollama")
    if s.llm_provider == "hosted":
        logger.warning("LLM_PROVIDER=hosted is not implemented; using the deterministic fallback")
    return AIGateway(None, provider=s.llm_provider)