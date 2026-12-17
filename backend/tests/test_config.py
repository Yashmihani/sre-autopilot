import json
import logging

import pytest

from app.config import Settings
from app.core.logging import JsonFormatter


def make(**overrides) -> Settings:
    # _env_file=None so a developer's real .env cannot affect the tests
    return Settings(_env_file=None, **overrides)


def test_defaults_load():
    s = make()
    assert s.infra_mode == "docker"
    assert s.jwt_expire_minutes == 60
    assert s.cors_origin_list == ["http://localhost:5173"]


def test_cors_list_parsing():
    s = make(cors_origins="http://a.com, https://b.com ,")
    assert s.cors_origin_list == ["http://a.com", "https://b.com"]


def test_managed_label_split():
    assert make().managed_label == ("sre-autopilot.managed", "true")


def test_production_rejects_placeholder_secrets():
    with pytest.raises(ValueError, match="Insecure production configuration"):
        make(app_env="production")


def test_production_accepts_strong_secrets():
    s = make(
        app_env="production",
        jwt_secret="x" * 48,
        executor_shared_secret="y" * 32,
        admin_password="a-real-password-123",
    )
    assert s.is_production


def test_out_of_range_value_rejected():
    with pytest.raises(ValueError):
        make(detection_cpu_threshold=500)


def test_json_formatter_includes_extra_fields():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    record.incident_id = "INC-0001"
    out = json.loads(JsonFormatter().format(record))
    assert out["message"] == "hello world"
    assert out["incident_id"] == "INC-0001"
    assert out["level"] == "INFO"

def test_database_url_is_normalised_for_asyncpg():
    s = make(database_url="postgresql://u:p@host.neon.tech/db?sslmode=require&channel_binding=require")
    assert s.database_url == "postgresql+asyncpg://u:p@host.neon.tech/db?ssl=require"
    assert make(database_url="postgres://u:p@h/db").database_url == "postgresql+asyncpg://u:p@h/db"