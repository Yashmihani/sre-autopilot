from app.database.base import Base
import app.database.models  # noqa: F401

EXPECTED_TABLES = {
    "roles", "permissions", "role_permissions", "users", "services", "system_metrics",
    "incidents", "incident_logs", "rca_reports", "agent_executions", "agent_messages",
    "remediation_plans", "approval_requests", "recovery_executions", "audit_logs",
}


def test_all_tables_registered():
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_unique_and_fk_constraints():
    incidents = Base.metadata.tables["incidents"]
    assert incidents.c.public_id.unique
    fks = {fk.target_fullname for fk in incidents.foreign_keys}
    assert fks == {"services.id"}
    rca = Base.metadata.tables["rca_reports"]
    assert rca.c.incident_id.unique


def test_hot_path_indexes_exist():
    names = {ix.name for t in Base.metadata.tables.values() for ix in t.indexes}
    assert "ix_incidents_fingerprint_detected" in names
    assert "ix_system_metrics_service_ts" in names
    assert "ix_audit_logs_entity" in names