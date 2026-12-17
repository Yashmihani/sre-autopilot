"""Rule-based detection (pure functions and a small state machine; no I/O).

Categories are inferred ONLY from symptoms (metrics and log signatures). The injected
scenario is never read, so detection accuracy can be measured honestly.
"""

from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass, field

from app.database.models.enums import Severity
from app.infra.base import LogEntry, ServiceSnapshot

WARN_LEVELS = frozenset({"WARN", "ERROR", "FATAL"})
MAX_WINDOW = 300
MAX_EVIDENCE = 60

# (category, pattern), in priority order. Known-error signatures, as in a real runbook.
LOG_SIGNATURES = (
    ("db_connection_timeout", re.compile(r"database connection|connection pool|could not connect to server", re.I)),
    ("memory_exhaustion", re.compile(r"memoryerror|gc overhead|heap usage|unable to allocate", re.I)),
    ("api_timeout", re.compile(r"upstream request timed out|504 gateway|circuit breaker", re.I)),
    ("failed_shipment_processing", re.compile(r"shipmentprocessingerror|failed to process shipment|dead-letter", re.I)),
    ("inventory_sync_failure", re.compile(r"inventory sync|sync job|sync lag", re.I)),
    ("repeated_exceptions", re.compile(r"unhandled exception|nullreferenceerror", re.I)),
    ("high_cpu", re.compile(r"slow request|worker queue|cpu saturation", re.I)),
    ("container_crash", re.compile(r"exited unexpectedly|fatal:|terminated unexpectedly", re.I)),
)

TITLES = {
    "db_connection_timeout": "Database connection timeouts",
    "memory_exhaustion": "Memory exhaustion",
    "api_timeout": "Upstream API timeouts",
    "failed_shipment_processing": "Shipment processing failures",
    "inventory_sync_failure": "Inventory synchronisation failures",
    "repeated_exceptions": "Repeated application exceptions",
    "high_cpu": "High CPU utilisation",
    "container_crash": "Service unreachable (container down)",
    "elevated_error_rate": "Elevated error rate",
    "high_latency": "High response latency",
}


@dataclass(frozen=True)
class Thresholds:
    cpu: float
    memory: float
    error_rate: float
    p95_ms: float
    consecutive: int
    unreachable_consecutive: int = 2


@dataclass(frozen=True)
class Detection:
    service: str
    category: str
    severity: Severity
    title: str
    description: str
    reasons: tuple[str, ...]
    fingerprint: str
    snapshot: ServiceSnapshot
    evidence_logs: tuple[LogEntry, ...]


def classify_logs(entries) -> str | None:
    """Most frequent known signature among WARN/ERROR/FATAL entries (INFO is ignored)."""
    counts: Counter = Counter()
    for e in entries:
        if e.level not in WARN_LEVELS:
            continue
        for category, pattern in LOG_SIGNATURES:
            if pattern.search(e.message):
                counts[category] += 1
                break
    return counts.most_common(1)[0][0] if counts else None


def breach_reasons(s: ServiceSnapshot, t: Thresholds) -> list[str]:
    reasons = []
    if (s.error_rate or 0) >= t.error_rate:
        reasons.append("error_rate")
    if (s.cpu_percent or 0) >= t.cpu:
        reasons.append("cpu")
    if (s.memory_percent or 0) >= t.memory:
        reasons.append("memory")
    if (s.p95_ms or 0) >= t.p95_ms:
        reasons.append("latency")
    return reasons


def category_from_metrics(reasons: list[str]) -> str:
    if "memory" in reasons:
        return "memory_exhaustion"
    if "cpu" in reasons:
        return "high_cpu"
    if "error_rate" in reasons:
        return "elevated_error_rate"
    return "high_latency"


def severity_for(s: ServiceSnapshot, reasons: list[str]) -> Severity:
    if not s.reachable:
        return Severity.CRITICAL
    err = s.error_rate or 0
    if err >= 0.5:
        return Severity.CRITICAL
    if err >= 0.3 or (s.cpu_percent or 0) >= 95 or (s.memory_percent or 0) >= 95:
        return Severity.HIGH
    if reasons == ["latency"]:
        return Severity.LOW
    return Severity.MEDIUM


def _describe(s: ServiceSnapshot, reasons: list[str]) -> str:
    if not s.reachable:
        return (
            f"Rule-based monitor flagged {s.name}: the service did not respond to health polling "
            f"(container state: {s.container_state})."
        )
    return (
        f"Rule-based monitor flagged {s.name}: error rate {(s.error_rate or 0):.0%}, "
        f"p95 latency {(s.p95_ms or 0):.0f} ms, CPU {(s.cpu_percent or 0):.0f}%, "
        f"memory {(s.memory_percent or 0):.0f}%. Thresholds breached: {', '.join(reasons)}. "
        "The category is a rule-based classification, not a confirmed root cause."
    )


@dataclass
class _State:
    breach_streak: int = 0
    unreachable_streak: int = 0
    window: list = field(default_factory=list)    # logs since the current streak began
    previous: list = field(default_factory=list)  # logs from the last healthy sample
    recent: deque = field(default_factory=lambda: deque(maxlen=100))


class Detector:
    def __init__(self, thresholds: Thresholds) -> None:
        self._t = thresholds
        self._state: dict[str, _State] = {}

    def reset(self, service: str) -> None:
        self._state.pop(service, None)

    def reset_all(self) -> None:
        """Forget every streak (used after a sleep gap or a correlated outage)."""
        self._state.clear()

    def evaluate(self, snap: ServiceSnapshot, new_logs: list[LogEntry]) -> Detection | None:
        st = self._state.setdefault(snap.name, _State())
        st.recent.extend(new_logs)

        if not snap.reachable:
            st.unreachable_streak += 1
            st.breach_streak = 0
            st.window.extend(new_logs)
            if st.unreachable_streak >= self._t.unreachable_consecutive:
                return self._fire(snap, st, ["unreachable"], forced="container_crash")
            return None

        st.unreachable_streak = 0
        reasons = breach_reasons(snap, self._t)
        if not reasons:
            st.breach_streak = 0
            st.window = []
            st.previous = list(new_logs)
            return None

        if st.breach_streak == 0:
            st.window = list(st.previous)  # include the sample just before the streak
        st.breach_streak += 1
        st.window.extend(new_logs)
        del st.window[:-MAX_WINDOW]
        if st.breach_streak >= self._t.consecutive:
            return self._fire(snap, st, reasons)
        return None

    def _fire(self, snap, st: _State, reasons: list[str], forced: str | None = None) -> Detection:
        category = forced or classify_logs(st.window) or category_from_metrics(reasons)
        evidence = tuple((st.window or list(st.recent))[-MAX_EVIDENCE:])
        detection = Detection(
            service=snap.name,
            category=category,
            severity=severity_for(snap, reasons),
            title=f"{TITLES[category]} on {snap.name}",
            description=_describe(snap, reasons),
            reasons=tuple(reasons),
            fingerprint=f"{snap.name}:{category}",
            snapshot=snap,
            evidence_logs=evidence,
        )
        self._state[snap.name] = _State(recent=st.recent)  # start fresh after firing
        return detection
    