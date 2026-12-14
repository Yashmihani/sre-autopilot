from app.rca.builder import DEFAULT_PREVENTION, PREVENTION_NOTE, ReportInputs, build_report, render_markdown
from app.rca.pdf import render_pdf

NOW = "2026-12-13T10:00:00+00:00"
T0 = "2026-12-13T09:00:00+00:00"


def logs():
    rows = [{"id": f"L{i}", "ts": T0, "level": "ERROR", "message": f"Connection pool exhausted: {i}/20 connections in use"}
            for i in range(1, 8)]
    rows.append({"id": "L8", "ts": T0, "level": "WARN", "message": "Retrying database connection (attempt 3/3)"})
    rows.append({"id": "L9", "ts": T0, "level": "INFO", "message": "GET /query 200 80ms"})
    return rows


def recovery(verified=True):
    return [{"step_index": 1, "action": "retry_db_connection", "status": "succeeded", "started_at": T0,
             "finished_at": "2026-12-13T09:01:20+00:00", "message": "resolved the condition",
             "verified_healthy": verified, "verification_attempts": 2,
             "approval": {"status": "approved", "decided_by": "alice", "reason": "ok"}}]


def make(status="resolved", triage=True, fallback=True, rec=None, cited=("L1", "L2", "M1"), category="db_connection_timeout",
         audit=None, log_rows=None):
    incident = {"public_id": "INC-0007", "title": "Database connection timeouts on database-service",
                "description": "Rule-based monitor flagged database-service", "service": "database-service",
                "severity": "critical", "status": status, "category": category, "source": "simulation",
                "detected_at": T0, "resolved_at": "2026-12-13T09:01:30+00:00" if status == "resolved" else None}
    tri = None
    if triage:
        tri = {"report": {"category": "db_connection_timeout", "severity": "critical", "summary": "pool exhausted",
                          "hypotheses": [{"cause": "Pool exhaustion", "confidence": 0.8, "evidence_ids": list(cited)}],
                          "investigation_steps": ["Check pool"], "caveats": ["Rule engine only"]},
               "model": None if fallback else "qwen", "used_fallback": fallback, "fallback_reason": None}
    return ReportInputs(incident=incident, metric={"health": "unhealthy", "error_rate": 0.6, "ts": T0},
                        logs=log_rows if log_rows is not None else logs(), triage=tri,
                        mitigation={"summary": "playbook", "actions": [{"action": "retry_db_connection"}],
                                    "model": None, "used_fallback": True},
                        recovery=recovery() if rec is None else rec,
                        audit=audit or [{"ts": T0, "action": "investigation.started", "details": {}}],
                        executions=[{"ts": T0, "agent": "triage", "status": "succeeded", "used_fallback": True}])


def test_evidence_and_hypotheses_are_kept_apart_and_citations_resolve():
    d = build_report(make(), NOW)
    ids = {e["id"] for e in d["evidence"]}
    assert {"M1", "L1", "L2", "R1"} <= ids
    assert {e["kind"] for e in d["evidence"]} == {"metric", "log", "recovery"}
    for h in d["hypotheses"]:
        assert set(h["evidence_ids"]) <= ids
        assert h["source"] == "rule-based engine"
    assert all("cause" not in e for e in d["evidence"])
    assert "INFO" not in {e.get("level") for e in d["evidence"]}


def test_unknown_cited_ids_are_ignored():
    d = build_report(make(cited=("L999", "L1")), NOW)
    assert "L999" not in {e["id"] for e in d["evidence"]}


def test_outcome_auto_remediated_with_time_to_resolve():
    o = build_report(make(), NOW)["outcome"]
    assert o["kind"] == "auto_remediated" and o["time_to_resolve_seconds"] == 90
    assert "verified recovery" in o["text"]


def test_resolved_without_verified_recovery_is_not_called_automated():
    o = build_report(make(rec=[]), NOW)["outcome"]
    assert o["kind"] == "manual" and "automated remediation:" not in o["text"]


def test_escalated_outcome_names_the_last_workflow_event():
    d = build_report(make(status="escalated", rec=recovery(False),
                          audit=[{"ts": T0, "action": "remediation.step_failed", "details": {"action": "x"}}]), NOW)
    assert d["outcome"]["kind"] == "escalated" and "remediation.step_failed" in d["outcome"]["text"]
    assert d["outcome"]["time_to_resolve_seconds"] is None
    assert "corroboration" not in d["hypotheses"][0]


def test_corroboration_is_hedged_and_only_on_the_top_hypothesis():
    h = build_report(make(), NOW)["hypotheses"][0]
    assert "does not prove" in h["corroboration"]


def test_no_investigation_is_stated_honestly():
    d = build_report(make(triage=False, rec=[]), NOW)
    assert d["hypotheses"] == [] and d["investigation"]["performed"] is False
    assert "No automated investigation" in d["summary"]
    assert "No hypotheses" in render_markdown(d)


def test_llm_source_is_labelled():
    d = build_report(make(fallback=False), NOW)
    assert d["hypotheses"][0]["source"] == "LLM (qwen)" and d["investigation"]["engine"] == "llm"


def test_prevention_is_class_specific_with_defaults():
    assert build_report(make(), NOW)["prevention"] != DEFAULT_PREVENTION
    assert build_report(make(category=None), NOW)["prevention"] == DEFAULT_PREVENTION


def test_markdown_structure_and_labels():
    md = render_markdown(build_report(make(), NOW))
    for heading in ("# Root Cause Analysis: INC-0007", "## Outcome", "## Confirmed evidence",
                    "## Hypotheses (not confirmed)", "## Recovery actions", "## Timeline",
                    "## Prevention recommendations"):
        assert heading in md
    assert PREVENTION_NOTE in md and "x7" in md  # repeated lines are collapsed with a count


def test_pdf_is_valid_and_survives_hostile_text():
    rows = logs() + [{"id": "L10", "ts": T0, "level": "ERROR", "message": "<b>unclosed & <script> \x00 \u65e5\u672c\u8a9e `x` | y"}]
    d = build_report(make(log_rows=rows, cited=("L10", "M1")), NOW)
    pdf = render_pdf(d)
    assert pdf.startswith(b"%PDF") and pdf.rstrip().endswith(b"%%EOF") and len(pdf) > 2000
    assert render_markdown(d)  # no exception
    render_pdf(build_report(make(triage=False, rec=[]), NOW))