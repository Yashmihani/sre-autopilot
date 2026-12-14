"""RCA report builder: pure functions (no I/O). Confirmed evidence and hypotheses are kept strictly apart."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

SCHEMA_VERSION = 1
TERMINAL_STATUSES = ("resolved", "escalated")
MAX_PATTERN_EVIDENCE = 6
MAX_TIMELINE = 40

_DIGITS = re.compile(r"\d+")
_LEVEL_RANK = {"FATAL": 0, "ERROR": 1, "WARN": 2}

PREVENTION_NOTE = (
    "General guidance for this class of failure. It is not derived from this incident's logs "
    "and does not confirm a root cause."
)

PREVENTION = {
    "db_connection_timeout": [
        "Alert on connection-pool utilisation (for example above 80%) before it is exhausted.",
        "Review pool sizes, connection timeouts and retry back-off against peak traffic.",
        "Add a database dependency check to readiness probes so unhealthy instances stop taking traffic.",
    ],
    "high_cpu": [
        "Alert on sustained CPU and worker-queue depth, not only on instantaneous spikes.",
        "Profile the hottest request handlers and add load tests for them.",
        "Configure autoscaling or request shedding before saturation.",
    ],
    "memory_exhaustion": [
        "Alert on heap growth rate so a leak is visible long before exhaustion.",
        "Bound caches with size limits and eviction policies.",
        "Run soak tests that watch memory over time.",
    ],
    "api_timeout": [
        "Set explicit timeouts, retries with back-off and circuit breakers on every upstream call.",
        "Track upstream latency and availability as separate signals.",
        "Define graceful degradation for when a dependency is slow.",
    ],
    "failed_shipment_processing": [
        "Monitor the dead-letter queue depth and age.",
        "Validate shipment manifests at ingestion and fail fast with a clear error.",
        "Track carrier API error rates separately from internal errors.",
    ],
    "inventory_sync_failure": [
        "Make sync jobs idempotent and version-aware, and alert on sync lag.",
        "Reconcile snapshots against the source of truth on a schedule.",
        "Alert on repeated version conflicts for the same item.",
    ],
    "repeated_exceptions": [
        "Group exceptions by signature and alert on a new or rapidly growing signature.",
        "Add input validation and regression tests for the failing code path.",
        "Use staged rollouts so a faulty release affects few requests.",
    ],
    "container_crash": [
        "Alert on container exits and restart counts, and capture exit codes.",
        "Set resource requests and limits based on measured usage.",
        "Add liveness and readiness probes that reflect real service health.",
    ],
}
DEFAULT_PREVENTION = [
    "Add alerting for the symptoms observed here (error rate, latency, resource usage).",
    "Improve log signatures for this failure so the cause is identifiable from logs alone.",
    "Review monitoring thresholds and runbooks for this service.",
]

SOURCE_LABELS = {"monitor": "the rule-based monitor", "simulation": "a failure simulation", "manual": "a manual report"}


def fmt_ts(value) -> str:
    """'2026-12-13T14:05:01.826524+00:00' -> '2026-12-13 14:05:01 UTC' (stored values are UTC)."""
    return "n/a" if not value else str(value)[:19].replace("T", " ") + " UTC"


@dataclass
class ReportInputs:
    incident: dict
    metric: dict | None = None
    logs: list = field(default_factory=list)        # {id: "L1", ts, level, message}
    triage: dict | None = None                       # {report, model, used_fallback, fallback_reason}
    mitigation: dict | None = None                   # {summary, actions, model, used_fallback}
    recovery: list = field(default_factory=list)
    audit: list = field(default_factory=list)        # {ts, action, details}
    executions: list = field(default_factory=list)   # {ts, agent, status, used_fallback}


def _seconds(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds(), 1)


def _n(log_id: str) -> int:
    return int(log_id[1:]) if log_id[1:].isdigit() else 0


def verification_text(r: dict) -> str:
    verified, attempts = r.get("verified_healthy"), r.get("verification_attempts")
    if verified is True:
        return f"health verified after {attempts} polling attempt(s)"
    if verified is False:
        return f"health NOT confirmed after {attempts} polling attempt(s)"
    return "no verification (read-only or not required)"


def approval_text(r: dict) -> str:
    a = r.get("approval")
    if not a:
        return "not required"
    who = f" by {a['decided_by']}" if a.get("decided_by") else ""
    return f"{a['status']}{who}"


def _recovery_text(r: dict) -> str:
    text = f"{r['action']} -> {r['status']}"
    if r.get("message"):
        text += f": {r['message']}"
    return f"{text}; {verification_text(r)}; approval {approval_text(r)}"


def _investigation(inp: ReportInputs) -> tuple[list[dict], dict]:
    empty = {"performed": False, "engine": None, "model": None, "category": None, "severity": None,
             "summary": None, "caveats": [], "steps": [], "fallback_reason": None, "mitigation": None}
    tri = inp.triage
    if tri is None:
        return [], empty
    rep = tri["report"]
    rule_based = bool(tri.get("used_fallback"))
    source = "rule-based engine" if rule_based else f"LLM ({tri.get('model') or 'unknown model'})"
    hyps = sorted(
        ({"cause": h["cause"], "confidence": h["confidence"], "evidence_ids": list(h.get("evidence_ids", [])),
          "source": source} for h in rep.get("hypotheses", [])),
        key=lambda h: -h["confidence"],
    )
    mit = None
    if inp.mitigation:
        m = inp.mitigation
        mit = {"summary": m.get("summary"), "actions": [a.get("action") for a in m.get("actions", [])],
               "engine": "rule-based engine" if m.get("used_fallback") else f"LLM ({m.get('model')})"}
    return hyps, {
        "performed": True, "engine": "rule_based" if rule_based else "llm", "model": tri.get("model"),
        "category": rep.get("category"), "severity": rep.get("severity"), "summary": rep.get("summary"),
        "caveats": list(rep.get("caveats", [])), "steps": list(rep.get("investigation_steps", [])),
        "fallback_reason": tri.get("fallback_reason"), "mitigation": mit,
    }


def _evidence(inp: ReportInputs, hyps: list[dict]) -> list[dict]:
    items = []
    m = inp.metric
    if m:
        detail = ", ".join(f"{k}={v}" for k, v in m.items() if k != "ts")
        items.append({"id": "M1", "kind": "metric", "ts": m.get("ts"), "text": f"Latest sample at detection: {detail}"})
    else:
        items.append({"id": "M1", "kind": "metric", "ts": None,
                      "text": "No metric sample was available near the time of detection."})

    by_id = {entry["id"]: entry for entry in inp.logs}
    key = lambda e: (e["level"], _DIGITS.sub("N", e["message"]))  # noqa: E731
    counts = Counter(key(e) for e in inp.logs)
    firsts: dict = {}
    for entry in inp.logs:
        firsts.setdefault(key(entry), entry)

    chosen: dict[str, dict] = {}
    for h in hyps:  # cited lines first; ids that do not exist are ignored
        for ref in h["evidence_ids"]:
            if ref in by_id:
                chosen[ref] = by_id[ref]
    ranked = sorted((k for k in firsts if k[0] in _LEVEL_RANK),
                    key=lambda k: (_LEVEL_RANK[k[0]], -counts[k], _n(firsts[k]["id"])))
    for k in ranked[:MAX_PATTERN_EVIDENCE]:
        chosen.setdefault(firsts[k]["id"], firsts[k])
    for entry in sorted(chosen.values(), key=lambda e: _n(e["id"])):
        items.append({"id": entry["id"], "kind": "log", "ts": entry["ts"], "level": entry["level"],
                      "text": entry["message"][:300], "occurrences": counts[key(entry)]})
    for i, r in enumerate(inp.recovery, 1):
        items.append({"id": f"R{i}", "kind": "recovery", "ts": r.get("finished_at") or r.get("started_at"),
                      "text": _recovery_text(r)})
    return items


def _outcome(inc: dict, recovery: list[dict], audit: list[dict]) -> dict:
    verified = next((r for r in recovery if r.get("verified_healthy")), None)
    ttr = _seconds(inc["detected_at"], inc.get("resolved_at"))
    if inc["status"] == "resolved":
        if verified:
            kind = "auto_remediated"
            text = (f"Resolved by automated remediation: '{verified['action']}' was followed by verified "
                    "recovery (consecutive healthy health checks).")
        else:
            kind = "manual"
            text = "Resolved without a verified automated recovery (resolved manually or outside the remediation workflow)."
    else:
        kind = "escalated"
        text = "Escalated to human operators: automated remediation did not confirm recovery."
        last = next((a["action"] for a in reversed(audit)
                     if a["action"].startswith(("remediation.", "approval.", "orchestrator."))), None)
        if last:
            text += f" Last workflow event: {last}."
    return {"status": inc["status"], "kind": kind, "text": text, "time_to_resolve_seconds": ttr}


def _timeline(inp: ReportInputs) -> list[dict]:
    inc = inp.incident
    rows = [{"ts": inc["detected_at"], "title": f"Incident detected by {SOURCE_LABELS.get(inc['source'], inc['source'])}"}]
    for a in inp.audit:
        extra = (a.get("details") or {}).get("action")
        rows.append({"ts": a["ts"], "title": a["action"] + (f" ({extra})" if extra else "")})
    for e in inp.executions:
        rows.append({"ts": e["ts"], "title": f"{e['agent']} agent {e['status']}"
                                              + (" [rule-based]" if e.get("used_fallback") else "")})
    if inc.get("resolved_at"):
        rows.append({"ts": inc["resolved_at"], "title": "Incident resolved"})
    rows.sort(key=lambda r: r["ts"])
    return rows[:MAX_TIMELINE]


def build_report(inp: ReportInputs, generated_at: str) -> dict:
    inc = inp.incident
    hyps, investigation = _investigation(inp)
    verified = next((r for r in inp.recovery if r.get("verified_healthy")), None)
    if hyps and verified and investigation["category"] != "unknown":
        hyps[0]["corroboration"] = (
            f"A remediation ('{verified['action']}') was followed by verified recovery. "
            "This is consistent with the hypothesis but does not prove it."
        )
    outcome = _outcome(inc, inp.recovery, inp.audit)

    parts = [f"{inc['title']} (severity {inc['severity']}) was detected at {fmt_ts(inc['detected_at'])} by "
             f"{SOURCE_LABELS.get(inc['source'], inc['source'])}."]
    if investigation["performed"]:
        label = "rule-based" if investigation["engine"] == "rule_based" else "LLM-assisted"
        parts.append(f"The {label} investigation classified it as '{investigation['category']}'. "
                     "This classification is a hypothesis, not a confirmed root cause.")
    else:
        parts.append("No automated investigation was recorded for this incident.")
    parts.append(outcome["text"])

    return {
        "version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "incident": dict(inc),
        "outcome": outcome,
        "summary": " ".join(parts),
        "investigation": investigation,
        "evidence": _evidence(inp, hyps),
        "hypotheses": hyps,
        "recovery": list(inp.recovery),
        "timeline": _timeline(inp),
        "prevention": list(PREVENTION.get(inc.get("category") or "", DEFAULT_PREVENTION)),
    }


def meta_rows(d: dict) -> list[tuple[str, str]]:
    inc, inv, out = d["incident"], d["investigation"], d["outcome"]
    ttr = out["time_to_resolve_seconds"]
    engine = {"rule_based": "Rule-based engine", "llm": f"LLM ({inv['model']})"}.get(inv["engine"], "None recorded")
    return [
        ("Service", inc["service"]), ("Severity", inc["severity"]), ("Status", inc["status"]),
        ("Monitor category (hint)", inc.get("category") or "n/a"), ("Source", inc["source"]),
        ("Detected", fmt_ts(inc["detected_at"])),
        ("Resolved", fmt_ts(inc["resolved_at"]) if inc.get("resolved_at") else "not resolved"),
        ("Time to resolve", f"{ttr:.0f} s" if ttr is not None else "n/a"),
        ("Investigation engine", engine), ("Report generated", fmt_ts(d["generated_at"])),
    ]


def _md(text) -> str:
    return str(text if text is not None else "").replace("`", "'").replace("|", "/").replace("\n", " ")


def render_markdown(d: dict) -> str:
    inc, outc, inv = d["incident"], d["outcome"], d["investigation"]
    L = [f"# Root Cause Analysis: {_md(inc.get('public_id') or inc['title'])}", "", f"**{_md(inc['title'])}**", "",
         "| | |", "|---|---|"]
    L += [f"| {label} | {_md(value)} |" for label, value in meta_rows(d)]
    L += ["", "## Outcome", "", _md(outc["text"]), "", "## Summary", "", _md(d["summary"]), ""]
    if inc.get("description"):
        L += ["### Monitor description", "", _md(inc["description"]), ""]

    L += ["## Confirmed evidence", "", "_Observed by the platform: metrics, log lines and recorded actions._", ""]
    for e in d["evidence"]:
        extra = f" x{e['occurrences']}" if e.get("occurrences", 1) > 1 else ""
        level = f" {e['level']}" if e.get("level") else ""
        L.append(f"- **[{e['id']}]**{level}{extra}: `{_md(e['text'])}`")

    L += ["", "## Hypotheses (not confirmed)", "",
          "_Hypotheses are inferences from the evidence above. They are not established facts._", ""]
    if not d["hypotheses"]:
        L.append("No hypotheses: no automated investigation was recorded.")
    for h in d["hypotheses"]:
        cites = ", ".join(h["evidence_ids"]) or "none"
        L.append(f"- **{_md(h['cause'])}**: confidence {h['confidence']:.0%} ({h['source']}); cites {cites}")
        if h.get("corroboration"):
            L.append(f"  - {_md(h['corroboration'])}")
    if inv["performed"]:
        for c in inv["caveats"]:
            L.append(f"- _Caveat:_ {_md(c)}")
        if inv["steps"]:
            L += ["", "### Recommended investigation steps", ""] + [f"- {_md(s)}" for s in inv["steps"]]
        if inv["mitigation"]:
            m = inv["mitigation"]
            L += ["", f"### Proposed mitigation ({m['engine']})", "", _md(m["summary"]),
                  "", "Proposed actions: " + ", ".join(m["actions"])]

    L += ["", "## Recovery actions", ""]
    if not d["recovery"]:
        L.append("No recovery actions were executed.")
    for r in d["recovery"]:
        L.append(f"- **{r['action']}**: {r['status']}; {verification_text(r)}; approval {approval_text(r)}")

    L += ["", "## Timeline", ""] + [f"- {fmt_ts(t['ts'])}: {_md(t['title'])}" for t in d["timeline"]]
    L += ["", "## Prevention recommendations", "", f"_{PREVENTION_NOTE}_", ""]
    L += [f"- {_md(p)}" for p in d["prevention"]]
    return "\n".join(L) + "\n"