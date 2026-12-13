"""Deterministic triage and mitigation (no LLM). Also the baseline the evaluation compares against."""

import re

from app.ai.evidence import EvidenceBundle
from app.ai.schemas import CATEGORIES, Hypothesis, MitigationProposal, ProposedAction, TriageReport
from app.monitoring.rules import LOG_SIGNATURES, TITLES, WARN_LEVELS, classify_logs

_PATTERNS = dict(LOG_SIGNATURES)
_POLLING = re.compile(r"health polling failed", re.I)

CAUSES = {
    "db_connection_timeout": "The service cannot obtain database connections (pool exhaustion or an unreachable database).",
    "high_cpu": "Sustained CPU saturation is delaying request handling.",
    "memory_exhaustion": "Memory is growing without eviction, likely a leak or an unbounded cache.",
    "api_timeout": "An upstream dependency is timing out.",
    "failed_shipment_processing": "Shipment processing is failing against the carrier API or on manifest validation.",
    "inventory_sync_failure": "Inventory synchronisation is failing on version conflicts or stale snapshots.",
    "repeated_exceptions": "A code path is raising unhandled exceptions repeatedly.",
    "container_crash": "The service process is down and did not respond to health polling.",
    "elevated_error_rate": "The error rate is elevated but the logs match no known signature.",
    "high_latency": "Latency is elevated but the logs match no known signature.",
    "unknown": "Insufficient evidence to identify a cause.",
}

INVESTIGATION = {
    "db_connection_timeout": ["Check pool utilisation and waiter counts", "Verify database reachability", "Review recent connection errors"],
    "high_cpu": ["Identify hot request handlers", "Check worker queue depth", "Compare CPU against request volume"],
    "memory_exhaustion": ["Inspect heap and cache growth over time", "Check for missing eviction", "Review GC pauses"],
    "api_timeout": ["Check upstream dependency health", "Review circuit breaker state", "Compare latency per endpoint"],
    "failed_shipment_processing": ["Inspect failed manifests in the dead-letter queue", "Check carrier API status"],
    "inventory_sync_failure": ["Compare snapshot versions with the source of truth", "Check the warehouse feed"],
    "repeated_exceptions": ["Review the exception stack trace and the failing payload", "Check recent deployments"],
    "container_crash": ["Inspect the container exit code and last logs", "Check resource limits"],
    "elevated_error_rate": ["Collect additional diagnostics", "Review error responses by endpoint"],
    "high_latency": ["Collect additional diagnostics", "Check dependency latency"],
    "unknown": ["Collect diagnostics and re-run the health check"],
}

# Ordered least to most disruptive. Later steps only run if verification shows the earlier ones did not fix it.
PLAYBOOK = {
    "db_connection_timeout": ["collect_diagnostics", "retry_db_connection", "restart_simulated_service"],
    "high_cpu": ["collect_diagnostics", "restart_simulated_service"],
    "memory_exhaustion": ["collect_diagnostics", "clear_test_cache", "restart_simulated_service"],
    "api_timeout": ["collect_diagnostics", "restart_simulated_service"],
    "failed_shipment_processing": ["collect_diagnostics", "restart_simulated_service"],
    "inventory_sync_failure": ["collect_diagnostics", "clear_test_cache", "restart_simulated_service"],
    "repeated_exceptions": ["collect_diagnostics", "restart_simulated_service"],
    "container_crash": ["restart_container"],
    "elevated_error_rate": ["collect_diagnostics", "trigger_health_check"],
    "high_latency": ["collect_diagnostics", "trigger_health_check"],
    "unknown": ["collect_diagnostics", "trigger_health_check"],
}

ACTION_RATIONALE = {
    "collect_diagnostics": "Gather a fresh snapshot and recent logs (read-only).",
    "trigger_health_check": "Re-run the health check to confirm the current state (read-only).",
    "clear_test_cache": "Clear the cache to relieve memory pressure or stale data.",
    "retry_db_connection": "Re-establish the database connection pool.",
    "restart_simulated_service": "Restart the service process if softer actions do not recover it.",
    "restart_container": "The service is down; restart its container.",
}

_CAVEATS = [
    "Produced by the deterministic rule engine, which only recognises a fixed set of known signatures.",
    "The category is a classification from symptoms, not a confirmed root cause.",
]


def triage_fallback(bundle: EvidenceBundle) -> TriageReport:
    category = classify_logs(bundle.logs)
    polling = [e.id for e in bundle.logs if _POLLING.search(e.message)]

    if category:
        pattern = _PATTERNS[category]
        ids = [e.id for e in bundle.logs if e.level in WARN_LEVELS and pattern.search(e.message)]
        confidence = min(0.85, 0.55 + 0.05 * len(ids))
        basis = f"{len(ids)} log line(s) match the known signature"
    elif polling:
        category, ids, confidence = "container_crash", polling, 0.6
        basis = "the monitor could not reach the service"
    else:
        hint = bundle.detected_category
        category = hint if hint in CATEGORIES else "unknown"
        ids = [e.id for e in bundle.logs if e.level in ("ERROR", "FATAL")][:3]
        confidence = 0.1 if category == "unknown" else 0.35
        basis = "no known log signature matched; the classification rests on metrics"

    return TriageReport(
        category=category,
        severity=bundle.severity_hint if bundle.severity_hint in ("low", "medium", "high", "critical") else "medium",
        summary=f"{TITLES.get(category, 'Unclassified incident')} on {bundle.service}: {basis} (rule-based triage).",
        hypotheses=[Hypothesis(cause=CAUSES[category], confidence=round(confidence, 2), evidence_ids=ids[:5] + ["M1"])],
        investigation_steps=INVESTIGATION[category][:5],
        caveats=list(_CAVEATS),
    )


def mitigation_fallback(report: TriageReport) -> MitigationProposal:
    actions = PLAYBOOK.get(report.category, PLAYBOOK["unknown"])
    return MitigationProposal(
        summary=f"Playbook for {report.category}: least disruptive actions first; later steps run only if verification fails.",
        actions=[ProposedAction(action=a, rationale=ACTION_RATIONALE[a]) for a in actions],
    )