import itertools
from datetime import datetime, timezone

import pytest

from app.database.models.enums import Severity
from app.infra.base import LogEntry, ServiceSnapshot
from app.monitoring.rules import Detector, Thresholds, classify_logs

T = Thresholds(cpu=85, memory=90, error_rate=0.2, p95_ms=1500, consecutive=3)
NOW = datetime.now(timezone.utc)
_ids = itertools.count(1)


def snap(name="order-service", *, reachable=True, cpu=20.0, mem=30.0, err=0.01, p95=100.0):
    if not reachable:
        return ServiceSnapshot(name=name, reachable=False, health="unhealthy", container_state="exited",
                               cpu_percent=None, memory_percent=None, error_rate=None, p95_ms=None,
                               request_count=None, ts=NOW, error="process exited")
    return ServiceSnapshot(name=name, reachable=True, health="healthy", container_state="running",
                           cpu_percent=cpu, memory_percent=mem, error_rate=err, p95_ms=p95,
                           request_count=50, ts=NOW)


def log(level, message):
    return LogEntry(id=next(_ids), ts=NOW, level=level, message=message, service="order-service")


def run(detector, snapshot, logs, times=3):
    result = None
    for _ in range(times):
        result = detector.evaluate(snapshot, logs)
    return result


def test_healthy_service_never_fires():
    d = Detector(T)
    assert all(d.evaluate(snap(), []) is None for _ in range(20))


def test_requires_consecutive_breaches():
    d = Detector(T)
    bad, ok = snap(cpu=95.0), snap()
    for s in (bad, bad, ok, bad, bad):
        assert d.evaluate(s, []) is None
    assert d.evaluate(bad, []) is not None


@pytest.mark.parametrize("kwargs", [{"cpu": 85.0}, {"mem": 90.0}, {"err": 0.2}, {"p95": 1500.0}])
def test_thresholds_are_inclusive(kwargs):
    assert run(Detector(T), snap(**kwargs), []) is not None


def test_unreachable_needs_two_samples_then_reports_crash():
    d = Detector(T)
    assert d.evaluate(snap(reachable=False), []) is None
    det = d.evaluate(snap(reachable=False), [])
    assert det.category == "container_crash" and det.severity == Severity.CRITICAL
    assert det.fingerprint == "order-service:container_crash"


CASES = [
    ("db_connection_timeout", dict(err=0.6, p95=1900.0), "Database connection timeout after 8000ms (pool=exhausted)"),
    ("memory_exhaustion", dict(mem=96.0, err=0.3), "MemoryError: unable to allocate buffer (heap 97% used)"),
    ("api_timeout", dict(err=0.45, p95=3500.0), "504 Gateway Timeout from upstream dependency"),
    ("failed_shipment_processing", dict(err=0.5), "ShipmentProcessingError: carrier API returned 502 for SHP-12345"),
    ("inventory_sync_failure", dict(err=0.4), "Inventory sync failed: version conflict on SKU-1234"),
    ("repeated_exceptions", dict(err=0.35), "Unhandled exception in request handler: KeyError: 'order_id'"),
    ("high_cpu", dict(cpu=92.0), "Slow request: handler exceeded 9000ms budget"),
]


@pytest.mark.parametrize("expected,metrics,message", CASES)
def test_category_comes_from_log_signatures(expected, metrics, message):
    det = run(Detector(T), snap(**metrics), [log("ERROR", message)])
    assert det.category == expected
    assert det.fingerprint == f"order-service:{expected}"
    assert "not a confirmed root cause" in det.description


@pytest.mark.parametrize(
    "metrics,expected",
    [(dict(cpu=95.0), "high_cpu"), (dict(mem=93.0), "memory_exhaustion"),
     (dict(p95=2500.0), "high_latency"), (dict(err=0.3), "elevated_error_rate")],
)
def test_metric_fallback_when_logs_have_no_signature(metrics, expected):
    assert run(Detector(T), snap(**metrics), []).category == expected


def test_logs_from_before_the_incident_are_ignored():
    d = Detector(T)
    d.evaluate(snap(), [log("WARN", "Retrying database connection (attempt 3/3)")])
    d.evaluate(snap(), [])
    det = run(d, snap(cpu=95.0), [log("ERROR", "Slow request: handler exceeded 9000ms budget")])
    assert det.category == "high_cpu"


def test_info_logs_are_not_used_for_classification():
    det = run(Detector(T), snap(cpu=95.0), [log("INFO", "Database connection pool ok")])
    assert det.category == "high_cpu"


@pytest.mark.parametrize(
    "metrics,expected",
    [(dict(err=0.55), Severity.CRITICAL), (dict(err=0.35), Severity.HIGH), (dict(cpu=96.0), Severity.HIGH),
     (dict(mem=95.0), Severity.HIGH), (dict(cpu=88.0), Severity.MEDIUM), (dict(mem=91.0), Severity.MEDIUM),
     (dict(p95=2000.0), Severity.LOW)],
)
def test_severity_mapping(metrics, expected):
    assert run(Detector(T), snap(**metrics), []).severity == expected


def test_state_resets_after_detection():
    d = Detector(T)
    assert run(d, snap(cpu=95.0), []) is not None
    assert d.evaluate(snap(cpu=95.0), []) is None
    assert d.evaluate(snap(cpu=95.0), []) is None
    assert d.evaluate(snap(cpu=95.0), []) is not None


def test_evidence_is_bounded_and_ordered():
    d = Detector(T)
    logs = [log("ERROR", "Connection pool exhausted: 20/20") for _ in range(100)]
    det = run(d, snap(err=0.6), logs, times=1)
    assert det is None
    det = run(d, snap(err=0.6), [], times=2)
    assert len(det.evidence_logs) == 60
    assert [e.id for e in det.evidence_logs] == sorted(e.id for e in det.evidence_logs)


def test_classify_logs_picks_most_frequent_signature():
    entries = [log("ERROR", "Connection pool exhausted: 20/20"), log("ERROR", "Connection pool exhausted: 20/20"),
               log("WARN", "Slow request: handler exceeded 9000ms budget")]
    assert classify_logs(entries) == "db_connection_timeout"
    assert classify_logs([]) is None