"""AutoGen ChatCompletionClient that routes every model call through the AIGateway.

AutoGen drives the agent loop; the gateway still provides timeouts, one repair retry,
the circuit breaker, evidence validation and the deterministic fallback.
"""

import logging
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from typing import Any

from autogen_core import CancellationToken
from autogen_core.models import (
    ChatCompletionClient,
    CreateResult,
    ModelCapabilities,
    ModelFamily,
    ModelInfo,
    RequestUsage,
    SystemMessage,
    UserMessage,
)
from autogen_core.tools import Tool, ToolSchema
from pydantic import BaseModel

from app.ai.gateway import AIGateway, GatewayResult

logger = logging.getLogger(__name__)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(part for part in content if isinstance(part, str))


def split_messages(messages: Sequence[Any]) -> tuple[str, str]:
    system = "\n".join(_text(m.content) for m in messages if isinstance(m, SystemMessage))
    user = "\n\n".join(_text(m.content) for m in messages if isinstance(m, UserMessage))
    return system, user


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class GatewayChatClient(ChatCompletionClient):
    """One instance per agent run. `last` holds the gateway result of the most recent call."""

    def __init__(
        self,
        gateway: AIGateway,
        schema: type[BaseModel],
        fallback: Callable[[], BaseModel],
        *,
        post_validate: Callable[[Any], Any] | None = None,
        max_tokens: int = 700,
        context_tokens: int = 4096,
    ) -> None:
        self._gateway = gateway
        self._schema = schema
        self._fallback = fallback
        self._post_validate = post_validate
        self._max_tokens = max_tokens
        self._context_tokens = context_tokens
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self.last: GatewayResult | None = None
        self.calls = 0

    # ---------------- model description ----------------
    @property
    def model_info(self) -> ModelInfo:
        return ModelInfo(
            vision=False,
            function_calling=False,  # tool calling is intentionally not offered to the model
            json_output=True,
            family=ModelFamily.UNKNOWN,
            structured_output=True,
        )

    @property
    def capabilities(self) -> ModelCapabilities:  # deprecated in AutoGen but still abstract
        return {"vision": False, "function_calling": False, "json_output": True}  # type: ignore[return-value]

    # ---------------- inference ----------------
    async def create(
        self,
        messages: Sequence[Any],
        *,
        tools: Sequence[Tool | ToolSchema] = (),
        tool_choice: Any = "auto",
        json_output: bool | type[BaseModel] | None = None,
        extra_create_args: Mapping[str, Any] = {},
        cancellation_token: CancellationToken | None = None,
    ) -> CreateResult:
        if tools:
            logger.warning("GatewayChatClient ignores tools", extra={"tool_count": len(tools)})
        system, user = split_messages(messages)
        result = await self._gateway.run(
            self._schema,
            system,
            user,
            self._fallback,
            post_validate=self._post_validate,
            max_tokens=self._max_tokens,
        )
        self.last = result
        self.calls += 1
        text = result.output.model_dump_json()
        prompt_tokens, completion_tokens = estimate_tokens(system + user), estimate_tokens(text)
        self._prompt_tokens += prompt_tokens
        self._completion_tokens += completion_tokens
        return CreateResult(
            finish_reason="stop",
            content=text,
            usage=RequestUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
            cached=False,
        )

    async def create_stream(
        self,
        messages: Sequence[Any],
        *,
        tools: Sequence[Tool | ToolSchema] = (),
        tool_choice: Any = "auto",
        json_output: bool | type[BaseModel] | None = None,
        extra_create_args: Mapping[str, Any] = {},
        cancellation_token: CancellationToken | None = None,
    ) -> AsyncGenerator[str | CreateResult, None]:
        yield await self.create(
            messages, tools=tools, tool_choice=tool_choice, json_output=json_output,
            extra_create_args=extra_create_args, cancellation_token=cancellation_token,
        )

    # ---------------- accounting ----------------
    def actual_usage(self) -> RequestUsage:
        return RequestUsage(prompt_tokens=self._prompt_tokens, completion_tokens=self._completion_tokens)

    def total_usage(self) -> RequestUsage:
        return self.actual_usage()

    def count_tokens(self, messages: Sequence[Any], *, tools: Sequence[Tool | ToolSchema] = ()) -> int:
        system, user = split_messages(messages)
        return estimate_tokens(system + user)

    def remaining_tokens(self, messages: Sequence[Any], *, tools: Sequence[Tool | ToolSchema] = ()) -> int:
        return max(0, self._context_tokens - self.count_tokens(messages, tools=tools))

    async def close(self) -> None:
        return None  # the gateway is owned by the application