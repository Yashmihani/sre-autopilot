"""Mitigation Agent: proposes a recovery plan. Its output is only a PROPOSAL; the safety layer decides."""

from app.ai.evidence import EvidenceBundle
from app.ai.fallback import mitigation_fallback
from app.ai.gateway import AIGateway, GatewayResult
from app.ai.prompts import MITIGATION_SYSTEM, mitigation_user_prompt
from app.ai.schemas import MitigationProposal, TriageReport


class MitigationAgent:
    name = "mitigation"

    def __init__(self, gateway: AIGateway) -> None:
        self._gateway = gateway

    @staticmethod
    def prompt(report: TriageReport, bundle: EvidenceBundle) -> str:
        return mitigation_user_prompt(report, bundle)

    async def propose(self, report: TriageReport, bundle: EvidenceBundle) -> GatewayResult[MitigationProposal]:
        return await self._gateway.run(
            MitigationProposal,
            MITIGATION_SYSTEM,
            self.prompt(report, bundle),
            lambda: mitigation_fallback(report),
            max_tokens=500,
        )