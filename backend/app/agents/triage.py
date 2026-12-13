"""Triage Agent: investigates one incident from an evidence bundle (LLM with deterministic fallback)."""

from app.ai.evidence import EvidenceBundle
from app.ai.fallback import triage_fallback
from app.ai.gateway import AIGateway, GatewayResult
from app.ai.prompts import TRIAGE_SYSTEM, triage_user_prompt
from app.ai.schemas import TriageReport
from app.ai.validation import validate_triage


class TriageAgent:
    name = "triage"

    def __init__(self, gateway: AIGateway) -> None:
        self._gateway = gateway

    @staticmethod
    def prompt(bundle: EvidenceBundle) -> str:
        return triage_user_prompt(bundle)

    async def investigate(self, bundle: EvidenceBundle) -> GatewayResult[TriageReport]:
        return await self._gateway.run(
            TriageReport,
            TRIAGE_SYSTEM,
            self.prompt(bundle),
            lambda: triage_fallback(bundle),
            # model output may only rely on evidence that really exists; otherwise the fallback runs
            post_validate=lambda report: validate_triage(report, bundle),
            max_tokens=700,
        )