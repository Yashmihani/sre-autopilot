"""Simulation engine: validates and injects failure scenarios through the infrastructure adapter."""

from dataclasses import dataclass

from app.infra.base import InfraError, InfrastructureAdapter
from app.simulation.model import SCENARIOS

DEFAULT_SERVICE = {
    "db_connection_timeout": "database-service",
    "high_cpu": "order-service",
    "memory_exhaustion": "warehouse-service",
    "api_timeout": "inventory-service",
    "failed_shipment_processing": "shipment-service",
    "inventory_sync_failure": "inventory-service",
    "repeated_exceptions": "order-service",
    "container_crash": "warehouse-service",
}


class SimulationError(Exception):
    """kind: unknown_service | unknown_scenario | conflict | infra"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class ScenarioInfo:
    id: str
    category: str
    description: str
    default_service: str
    default_duration_seconds: int = 300


def list_scenarios() -> list[ScenarioInfo]:
    return [
        ScenarioInfo(s.id, s.category, s.description, DEFAULT_SERVICE[s.id]) for s in SCENARIOS.values()
    ]


async def trigger_scenario(
    adapter: InfrastructureAdapter, service: str, scenario: str, duration_seconds: int
) -> None:
    if service not in adapter.service_names():
        raise SimulationError("unknown_service", f"Unknown service: {service}")
    if scenario not in SCENARIOS:
        raise SimulationError("unknown_scenario", f"Unknown scenario: {scenario}")
    try:
        await adapter.inject_chaos(service, scenario, duration_seconds)
    except ValueError as exc:  # e.g. the service is already down
        raise SimulationError("conflict", str(exc)) from None
    except InfraError as exc:
        raise SimulationError("infra", str(exc)) from None