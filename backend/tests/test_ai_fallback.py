import random

import pytest

from app.ai.evidence import EvidenceBundle
from app.ai.fallback import PLAYBOOK, mitigation_fallback, triage_fallback
from app.ai.schemas import ACTION_IDS, CATEGORIES
from app.ai.validation import validate_triage
from app.ai.schemas import Hypothesis, TriageReport
from app.simulation.model import ACTIONS, SCENARIOS, ServiceSimulator


class Clock:
    t = 1_000_000.0

    def __call__(self):
        return self.t


def bundle_for(scenario, service="order-service", seed=3):
    clock = Clock()
    sim = ServiceSimulator(service, rng=random.Random(seed), clock=clock)
    sim.inject(scenario, 900)
    for _ in range(30):
        clock.t += 1
        sim.tick()
    snap = sim.snapshot()
    return EvidenceBundle.from_parts(
        incident_ref="INC-0001", service=service, detected_category=None, severity_hint="high",
        metrics={k: snap[k] for k in ("health", "cpu_percent", "memory_percent", "error_rate", "p95_ms")},
        logs=[(e["ts"], e["level"], e["message"]) for e in sim.logs(limit=500)],
    )


def crash_bundle():
    return EvidenceBundle.from_parts(
        incident_ref="INC-0002", service="warehouse-service", detected_category=None, severity_hint="critical",
        metrics={"health": "unhealthy"},
        logs=[("t", "ERROR", "Health polling failed: process exited (container state: exited)")],
    )


def test_schema_literals_match_the_rest_of_the_system():
    assert set(CATEGORIES) == set(SCENARIOS) | {"elevated_error_rate", "high_latency", "unknown"}
    assert set(ACTION_IDS) == ACTIONS
    assert all(a in ACTIONS for actions in PLAYBOOK.values() for a in actions)
    assert set(PLAYBOOK) == set(CATEGORIES)


@pytest.mark.parametrize("scenario", sorted(s for s in SCENARIOS if s != "container_crash"))
def test_triage_fallback_classifies_from_logs_alone(scenario):
    bundle = bundle_for(scenario)
    report = triage_fallback(bundle)
    assert report.category == scenario
    h = report.hypotheses[0]
    assert 0 < h.confidence <= 0.85
    assert set(h.evidence_ids) <= bundle.valid_ids() and "M1" in h.evidence_ids
    assert any("deterministic" in c for c in report.caveats)
    assert validate_triage(report, bundle) == report  # grounded as produced


def test_crash_is_inferred_from_monitor_polling_failure():
    bundle = crash_bundle()
    report = triage_fallback(bundle)
    assert report.category == "container_crash" and report.severity == "critical"
    assert "L1" in report.hypotheses[0].evidence_ids


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_playbook_can_resolve_every_scenario(scenario):
    bundle = crash_bundle() if scenario == "container_crash" else bundle_for(scenario)
    plan = mitigation_fallback(triage_fallback(bundle))
    actions = [a.action for a in plan.actions]
    assert set(actions) & set(SCENARIOS[scenario].resolved_by), (scenario, actions)
    assert actions == list(dict.fromkeys(actions)) and len(actions) <= 4


def test_metrics_only_and_unknown_cases_are_conservative():
    hinted = EvidenceBundle.from_parts(
        incident_ref="X", service="order-service", detected_category="high_latency", severity_hint="low",
        metrics={"p95_ms": 2500}, logs=[],
    )
    report = triage_fallback(hinted)
    assert report.category == "high_latency" and report.hypotheses[0].confidence <= 0.35

    blank = EvidenceBundle.from_parts(
        incident_ref="X", service="order-service", detected_category=None, severity_hint="low",
        metrics={}, logs=[],
    )
    unknown = triage_fallback(blank)
    assert unknown.category == "unknown"
    plan = mitigation_fallback(unknown)
    assert not any(a.action.startswith("restart") for a in plan.actions)


def test_info_logs_never_drive_classification():
    bundle = EvidenceBundle.from_parts(
        incident_ref="X", service="order-service", detected_category=None, severity_hint="low",
        metrics={}, logs=[("t", "INFO", "Database connection pool ok")],
    )
    assert triage_fallback(bundle).category == "unknown"


def test_render_collapses_repeats_truncates_and_is_bounded():
    logs = [("t", "ERROR", f"Connection pool exhausted: {i}/20 connections in use") for i in range(50)]
    logs += [("t", "WARN", "x" * 500), ("t", "ERROR", "multi\nline")]
    logs += [("t", "INFO", f"unique message {chr(97 + i)}") for i in range(30)]
    bundle = EvidenceBundle.from_parts(
        incident_ref="X", service="s", detected_category=None, severity_hint="low", metrics={"cpu": 1}, logs=logs
    )
    text = bundle.render(max_groups=20)
    assert "x50" in text and text.count("Connection pool exhausted") == 1
    assert "more log patterns omitted" in text
    assert all(len(line) < 260 for line in text.splitlines())
    assert "multi line" in text and text.splitlines()[0].startswith("[M1]")


def _report(*hyps):
    return TriageReport(category="high_cpu", severity="high", summary="s" * 5, hypotheses=list(hyps))


def test_validation_drops_unknown_ids_and_caps_unsupported_hypotheses():
    bundle = bundle_for("high_cpu")
    good = Hypothesis(cause="cpu saturation", confidence=0.9, evidence_ids=["M1", "L1", "L999"])
    bad = Hypothesis(cause="made up", confidence=0.95, evidence_ids=["L999"])
    out = validate_triage(_report(good, bad), bundle)
    assert out.hypotheses[0].evidence_ids == ["M1", "L1"] and out.hypotheses[0].confidence == 0.9
    assert out.hypotheses[1].evidence_ids == [] and out.hypotheses[1].confidence == 0.3
    assert any("do not exist" in c for c in out.caveats)


def test_validation_rejects_fully_ungrounded_reports():
    bundle = bundle_for("high_cpu")
    with pytest.raises(ValueError):
        validate_triage(_report(Hypothesis(cause="made up", confidence=0.9, evidence_ids=["L999"])), bundle)