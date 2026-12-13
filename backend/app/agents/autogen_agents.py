"""Triage and Mitigation agents implemented on AutoGen's AssistantAgent.

Same interface as the direct agents. If the AutoGen path fails unexpectedly, the direct agent runs
instead, so an AutoGen problem can never stop an investigation.
"""

import logging
from collections.abc import Callable
from typing import Any

from autogen_agentchat.agents import AssistantAgent
from pydantic import BaseModel

from app.agents.mitigation import MitigationAgent
from app.agents.triage import TriageAgent
from app.ai.autogen_client import GatewayChatClient
from app.ai.evidence import EvidenceBundle
from app.ai.fallback import mitigation_fallback, triage_fallback
from app.ai.gateway import AIGateway, GatewayResult
from app.ai.prompts import MITIGATION_SYSTEM, TRIAGE_SYSTEM, mitigation_user_prompt, triage_user_prompt
from app.ai.schemas import MitigationProposal, TriageReport
from app.ai.validation import validate_triage

logger = logging.getLogger(__name__)


async def run_structured_agent(
    *,
    name: str,
    gateway: AIGateway,
    schema: type[BaseModel],
    system: str,
    prompt: str,
    fallback: Callable[[], BaseModel],
    post_validate: Callable[[Any], Any] | None = None,
    max_tokens: int = 700,
) -> GatewayResult:
    """Run one AutoGen AssistantAgent task whose model client is the gateway."""
    client = GatewayChatClient(gateway, schema, fallback, post_validate=post_validate, max_tokens=max_tokens)
    agent = AssistantAgent(
        name=name,
        model_client=client,
        system_message=system,
        output_content_type=schema,
        description=f"{name} agent of the SRE-Autopilot incident workflow",
    )
    task_result = await agent.run(task=prompt)
    parsed = next(
        (m.content for m in reversed(task_result.messages) if isinstance(getattr(m, "content", None), schema)),
        None,
    )
    last = client.last
    if parsed is None or last is None:
        raise RuntimeError("AutoGen agent produced no structured output")
    logger.info(
        "autogen_agent_run",
        extra={"agent": name, "model": last.model, "used_fallback": last.used_fallback,
               "messages": len(task_result.messages)},
    )
    return GatewayResult(
        output=parsed, used_fallback=last.used_fallback, model=last.model, latency_ms=last.latency_ms,
        fallback_reason=last.fallback_reason, attempts=last.attempts,
    )


class AutoGenTriageAgent:
    name = "triage"

    def __init__(self, gateway: AIGateway) -> None:
        self._gateway = gateway
        self._direct = TriageAgent(gateway)
        self.last_engine: str | None = None

    prompt = staticmethod(triage_user_prompt)

    async def investigate(self, bundle: EvidenceBundle) -> GatewayResult[TriageReport]:
        try:
            result = await run_structured_agent(
                name="triage", gateway=self._gateway, schema=TriageReport, system=TRIAGE_SYSTEM,
                prompt=self.prompt(bundle), fallback=lambda: triage_fallback(bundle),
                post_validate=lambda report: validate_triage(report, bundle), max_tokens=700,
            )
            self.last_engine = "autogen"
            return result
        except Exception:
            logger.exception("AutoGen triage failed; using the direct agent")
            self.last_engine = "direct"
            return await self._direct.investigate(bundle)


class AutoGenMitigationAgent:
    name = "mitigation"

    def __init__(self, gateway: AIGateway) -> None:
        self._gateway = gateway
        self._direct = MitigationAgent(gateway)
        self.last_engine: str | None = None

    prompt = staticmethod(mitigation_user_prompt)

    async def propose(self, report: TriageReport, bundle: EvidenceBundle) -> GatewayResult[MitigationProposal]:
        try:
            result = await run_structured_agent(
                name="mitigation", gateway=self._gateway, schema=MitigationProposal, system=MITIGATION_SYSTEM,
                prompt=self.prompt(report, bundle), fallback=lambda: mitigation_fallback(report), max_tokens=500,
            )
            self.last_engine = "autogen"
            return result
        except Exception:
            logger.exception("AutoGen mitigation failed; using the direct agent")
            self.last_engine = "direct"
            return await self._direct.propose(report, bundle)