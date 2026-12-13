"""Structured outputs exchanged between agents (also used as Ollama JSON schemas)."""

from typing import Literal, get_args

from pydantic import BaseModel, Field

Category = Literal[
    "db_connection_timeout", "high_cpu", "memory_exhaustion", "api_timeout",
    "failed_shipment_processing", "inventory_sync_failure", "repeated_exceptions",
    "container_crash", "elevated_error_rate", "high_latency", "unknown",
]
CATEGORIES = get_args(Category)

SeverityLiteral = Literal["low", "medium", "high", "critical"]

ActionId = Literal[
    "collect_diagnostics", "trigger_health_check", "clear_test_cache",
    "retry_db_connection", "restart_simulated_service", "restart_container",
]
ACTION_IDS = get_args(ActionId)


class Hypothesis(BaseModel):
    cause: str = Field(min_length=3, max_length=300)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(max_length=8)


class TriageReport(BaseModel):
    category: Category
    severity: SeverityLiteral
    summary: str = Field(min_length=3, max_length=600)
    hypotheses: list[Hypothesis] = Field(min_length=1, max_length=3)
    investigation_steps: list[str] = Field(default_factory=list, max_length=5)
    caveats: list[str] = Field(default_factory=list, max_length=5)


class ProposedAction(BaseModel):
    action: ActionId
    rationale: str = Field(default="", max_length=300)


class MitigationProposal(BaseModel):
    summary: str = Field(min_length=3, max_length=400)
    actions: list[ProposedAction] = Field(min_length=1, max_length=4)