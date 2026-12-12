"""Permission catalogue and role -> permission mapping (seeded into the DB at startup)."""

PERMISSIONS: dict[str, str] = {
    "read:dashboard": "View dashboard and overview metrics",
    "read:incidents": "View incidents, logs and timelines",
    "read:monitoring": "View services and metrics",
    "read:reports": "View and download RCA reports",
    "read:agents": "View AI agent activity",
    "read:approvals": "View approval requests and history",
    "write:incidents": "Create and update incidents",
    "simulate:trigger": "Trigger failure simulations",
    "run:investigation": "Start AI investigations and plan remediation",
    "approve:remediation": "Approve or reject remediation actions",
    "manage:users": "Change user roles and activation",
    "read:audit": "View the audit log",
    "manage:settings": "Change system settings",
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    "viewer": "Read-only access",
    "operator": "Can run simulations, investigations and approve remediation",
    "admin": "Full access including user management and settings",
}

_VIEWER = {
    "read:dashboard", "read:incidents", "read:monitoring",
    "read:reports", "read:agents", "read:approvals",
}
_OPERATOR_EXTRA = {
    "write:incidents", "simulate:trigger", "run:investigation", "approve:remediation",
}

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset(_VIEWER),
    "operator": frozenset(_VIEWER | _OPERATOR_EXTRA),
    "admin": frozenset(PERMISSIONS),
}