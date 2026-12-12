"""Pick the infrastructure adapter from INFRA_MODE."""

from functools import lru_cache

from app.config import get_settings
from app.infra.base import InfrastructureAdapter
from app.infra.cloud_sim_adapter import CloudSimAdapter
from app.infra.docker_adapter import DockerAdapter


@lru_cache
def get_adapter() -> InfrastructureAdapter:
    s = get_settings()
    if s.infra_mode == "cloud_sim":
        return CloudSimAdapter()
    return DockerAdapter(
        host=s.sim_host,
        base_port=s.sim_base_port,
        control_token=s.sim_control_token,
        executor_url=s.executor_url,
        executor_secret=s.executor_shared_secret,
        timeout=s.sim_request_timeout_seconds,
        executor_timeout=s.executor_request_timeout_seconds,
    )