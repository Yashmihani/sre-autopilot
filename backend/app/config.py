"""Application settings, loaded from environment variables / the root .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> parents[2] is the project root (where .env lives)
ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # ignore VITE_* and other non-backend variables
        case_sensitive=False,
    )

    # ---- App ----
    app_env: Literal["development", "production", "test"] = "development"
    demo_mode: bool = False

    # ---- Database ----
    database_url: str = "postgresql+asyncpg://sre:sre_password@localhost:5432/sre_autopilot"

    # ---- Auth ----
    jwt_secret: str = "change-me-to-a-long-random-string"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=60, ge=1, le=1440)
    admin_email: str = "admin@example.com"
    admin_username: str = "admin"
    admin_password: str = "change-me-admin-password"

    # ---- CORS (comma-separated string; see cors_origin_list) ----
    cors_origins: str = "http://localhost:5173"

    # ---- Infrastructure ----
    infra_mode: Literal["docker", "cloud_sim"] = "docker"
    managed_container_label: str = "sre-autopilot.managed=true"

    # ---- Simulated services (docker mode) ----
    sim_control_token: str = "change-me-sim-token"
    sim_host: str = "127.0.0.1"
    sim_base_port: int = Field(default=9101, ge=1024, le=65000)  # service i listens on base + i
    sim_request_timeout_seconds: float = Field(default=3.0, gt=0, le=30)

    # ---- Restricted Docker executor ----
    executor_url: str = "http://127.0.0.1:8100"
    executor_shared_secret: str = "change-me-executor-secret"
    executor_request_timeout_seconds: int = Field(default=30, ge=1, le=300)

    # ---- LLM ----
    llm_provider: Literal["ollama", "fallback", "hosted"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:1.5b-instruct"
    llm_timeout_seconds: int = Field(default=60, ge=1, le=600)
    llm_num_ctx: int = Field(default=4096, ge=512, le=32768)
    llm_keep_alive: str = "2m"
    agent_engine: Literal["autogen", "direct"] = "autogen"

    # ---- Monitoring / detection ----
    monitor_enabled: bool = True
    monitor_interval_seconds: int = Field(default=10, ge=1, le=3600)
    detection_cpu_threshold: float = Field(default=85, ge=1, le=100)
    detection_memory_threshold: float = Field(default=90, ge=1, le=100)
    detection_error_rate_threshold: float = Field(default=0.2, ge=0, le=1)
    detection_latency_p95_ms: int = Field(default=1500, ge=1)
    detection_consecutive_failures: int = Field(default=3, ge=1, le=100)
    incident_cooldown_seconds: int = Field(default=60, ge=0, le=3600)
    metrics_retention_hours: int = Field(default=24, ge=1)

    # ---- Safety / remediation ----
    approval_ttl_minutes: int = Field(default=30, ge=1, le=1440)
    action_timeout_seconds: int = Field(default=30, ge=1, le=300)

    # ---- Logging ----
    log_level: str = "INFO"
    log_json: bool = True

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, v: str) -> str:
        """Accept the URL as Neon/Render show it and make it asyncpg-compatible."""
        from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

        v = v.strip()
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+asyncpg://" + v[len("postgresql://"):]
        parts = urlsplit(v)
        query = []
        for key, value in parse_qsl(parts.query, keep_blank_values=True):
            if key == "sslmode":
                query.append(("ssl", value))
            elif key != "channel_binding":
                query.append((key, value))
        return urlunsplit(parts._replace(query=urlencode(query)))

    # ------------------------------------------------------------------
    @model_validator(mode="after")
    def _reject_weak_secrets_in_production(self) -> "Settings":
        if self.app_env == "production":
            problems = []
            if self.jwt_secret.startswith("change-me") or len(self.jwt_secret) < 32:
                problems.append("JWT_SECRET must be a random string of at least 32 characters")
            if self.executor_shared_secret.startswith("change-me") or len(self.executor_shared_secret) < 24:
                problems.append("EXECUTOR_SHARED_SECRET must be at least 24 characters and not a placeholder")
            if self.admin_password.startswith("change-me"):
                problems.append("ADMIN_PASSWORD must be changed from the placeholder")
            if problems:
                raise ValueError("Insecure production configuration: " + "; ".join(problems))
        return self

    # ---- Derived helpers ----
    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def managed_label(self) -> tuple[str, str]:
        """Split 'key=value' into (key, value) for container label matching."""
        key, _, value = self.managed_container_label.partition("=")
        return key.strip(), value.strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()