"""Import every model so Base.metadata knows about all tables."""

from app.database.models.agent import AgentExecution, AgentMessage
from app.database.models.audit import AuditLog
from app.database.models.auth import Permission, Role, User, role_permissions
from app.database.models.incident import Incident, IncidentLog, RcaReport
from app.database.models.infra import Service, SystemMetric
from app.database.models.remediation import ApprovalRequest, RecoveryExecution, RemediationPlan

__all__ = [
    "AgentExecution", "AgentMessage", "ApprovalRequest", "AuditLog", "Incident",
    "IncidentLog", "Permission", "RcaReport", "RecoveryExecution", "RemediationPlan",
    "Role", "Service", "SystemMetric", "User", "role_permissions",
]