"""The ONLY actions the platform can execute. Code, not data: neither the model nor the DB can extend it.

Every action takes NO parameters, so there is nothing a model could inject.
"""

from dataclasses import dataclass

from app.database.models.enums import RiskLevel


@dataclass(frozen=True)
class ActionSpec:
    id: str
    description: str
    risk: str
    requires_approval: bool
    read_only: bool
    timeout_seconds: float
    cooldown_seconds: int  # minimum gap between runs on the same service


def _s(id, description, risk, approval, read_only, timeout, cooldown) -> ActionSpec:
    return ActionSpec(id, description, risk.value, approval, read_only, timeout, cooldown)


CATALOG: dict[str, ActionSpec] = {
    s.id: s
    for s in (
        _s("collect_diagnostics", "Collect a snapshot and recent logs (read-only)", RiskLevel.LOW, False, True, 15, 0),
        _s("trigger_health_check", "Re-run the service health check (read-only)", RiskLevel.LOW, False, True, 15, 0),
        _s("clear_test_cache", "Clear the designated test cache", RiskLevel.LOW, False, False, 20, 30),
        _s("retry_db_connection", "Re-establish the simulated database connection pool", RiskLevel.LOW, False, False, 20, 30),
        _s("restart_simulated_service", "Restart the simulated service process", RiskLevel.HIGH, True, False, 30, 120),
        _s("restart_container", "Restart the managed container", RiskLevel.HIGH, True, False, 60, 120),
    )
}

MAX_STEPS = 4
RISK_RANK = {"low": 0, "medium": 1, "high": 2}