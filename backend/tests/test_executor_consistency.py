import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from executor.allowlist import ALLOWED_ACTIONS, SERVICE_NAMES, container_for  # noqa: E402

from app.simulation.model import ACTIONS, SERVICE_NAMES as BACKEND_SERVICES  # noqa: E402


def test_actions_match_between_backend_and_executor():
    assert ALLOWED_ACTIONS == ACTIONS


def test_service_order_matches_port_mapping():
    # Both sides compute port = base + index, so order must be identical.
    assert SERVICE_NAMES == BACKEND_SERVICES


def test_container_names_match_compose():
    assert [container_for(s) for s in SERVICE_NAMES] == [
        "sre-order-service", "sre-inventory-service", "sre-warehouse-service",
        "sre-database-service", "sre-shipment-service",
    ]