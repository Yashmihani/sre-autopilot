"""Executor settings (env vars / root .env). Names match the backend's where shared."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[1]


class ExecutorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    executor_shared_secret: str = Field(default="change-me-executor-secret", min_length=12)
    executor_host: str = "127.0.0.1"
    executor_port: int = Field(default=8100, ge=1024, le=65535)

    managed_container_label: str = "sre-autopilot.managed=true"

    sim_control_token: str = Field(default="change-me-sim-token", min_length=8)
    sim_host: str = "127.0.0.1"
    sim_base_port: int = Field(default=9101, ge=1024, le=65000)

    action_timeout_seconds: int = Field(default=30, ge=1, le=300)
    docker_restart_timeout_seconds: int = Field(default=10, ge=1, le=60)

    @property
    def managed_label(self) -> tuple[str, str]:
        key, _, value = self.managed_container_label.partition("=")
        return key.strip(), value.strip()