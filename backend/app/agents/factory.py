"""Choose the agent implementation from AGENT_ENGINE."""

import logging

from app.agents.mitigation import MitigationAgent
from app.agents.triage import TriageAgent
from app.ai.gateway import AIGateway

logger = logging.getLogger(__name__)


def build_agents(gateway: AIGateway, engine: str):
    if engine == "autogen":
        try:
            from app.agents.autogen_agents import AutoGenMitigationAgent, AutoGenTriageAgent

            logger.info("Agent engine: autogen")
            return AutoGenTriageAgent(gateway), AutoGenMitigationAgent(gateway)
        except Exception:
            logger.exception("AutoGen could not be loaded; using the direct agents")
    logger.info("Agent engine: direct")
    return TriageAgent(gateway), MitigationAgent(gateway)