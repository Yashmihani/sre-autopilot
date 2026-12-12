"""Independent allowlist for the executor (stdlib only).

Deliberately NOT imported from the backend: the executor must stay safe even if the
backend is compromised. A backend test asserts the two lists agree.
"""

SERVICE_NAMES = (
    "order-service",
    "inventory-service",
    "warehouse-service",
    "database-service",
    "shipment-service",
)

# Actions performed by the Docker runtime. The ONLY Docker operation allowed is a restart.
DOCKER_ACTIONS = frozenset({"restart_container"})

# Actions forwarded to the simulated service's own authenticated /actions/{action} endpoint.
SERVICE_ACTIONS = frozenset(
    {
        "collect_diagnostics",
        "trigger_health_check",
        "clear_test_cache",
        "retry_db_connection",
        "restart_simulated_service",
    }
)

ALLOWED_ACTIONS = DOCKER_ACTIONS | SERVICE_ACTIONS


def container_for(service: str) -> str:
    """Container name is derived from the service name; callers never choose it."""
    if service not in SERVICE_NAMES:
        raise KeyError(service)
    return f"sre-{service}"


def port_for(service: str, base_port: int) -> int:
    return base_port + SERVICE_NAMES.index(service)