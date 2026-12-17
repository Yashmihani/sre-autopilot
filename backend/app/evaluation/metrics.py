"""Evaluation metrics: pure functions over trial results (no I/O)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TrialResult:
    mode: str
    scenario: str
    service: str
    seed: int
    detected: bool = False
    mttd_s: float | None = None              # simulated seconds, injection -> detection
    monitor_category: str | None = None
    severity: str | None = None
    triage_category: str | None = None
    triage_used_fallback: bool | None = None
    triage_latency_ms: int | None = None
    mitigation_latency_ms: int | None = None
    recovered: bool = False                  # resolved AND a verified healthy recovery exists
    mttr_s: float | None = None              # simulated seconds, injection -> resolution
    actions: list = field(default_factory=list)
    collateral_incidents: int = 0            # incidents opened on services that were NOT faulted
    final_status: str | None = None
    error: str | None = None


@dataclass
class CleanResult:
    seed: int
    ticks: int
    service_ticks: int
    incidents: int


def _vals(values):
    return [v for v in values if v is not None]


def mean(values) -> float | None:
    v = _vals(values)
    return round(sum(v) / len(v), 2) if v else None


def p95(values) -> float | None:
    v = sorted(_vals(values))
    return round(v[min(len(v) - 1, int(0.95 * len(v)))], 2) if v else None


def rate(num: int, den: int) -> float | None:
    return round(num / den, 3) if den else None


def ai_latency_ms(t: TrialResult) -> int | None:
    if t.triage_latency_ms is None or t.mitigation_latency_ms is None:
        return None
    return t.triage_latency_ms + t.mitigation_latency_ms


def summarize(trials: list[TrialResult]) -> dict:
    detected = [t for t in trials if t.detected]
    recovered = [t for t in detected if t.recovered]
    ai = [ai_latency_ms(t) for t in detected]
    mttr_with_ai = [
        t.mttr_s + ai_latency_ms(t) / 1000 for t in recovered if t.mttr_s is not None and ai_latency_ms(t) is not None
    ]
    return {
        "fault_trials": len(trials),
        "errors": sum(1 for t in trials if t.error),
        "detection_rate": rate(len(detected), len(trials)),
        "monitor_category_accuracy": rate(sum(1 for t in detected if t.monitor_category == t.scenario), len(detected)),
        "root_cause_accuracy": rate(sum(1 for t in detected if t.triage_category == t.scenario), len(detected)),
        "llm_output_used_rate": rate(sum(1 for t in detected if t.triage_used_fallback is False), len(detected)),
        "recovery_success_rate": rate(len(recovered), len(detected)),
        "collateral_incidents": sum(t.collateral_incidents for t in trials),
        "mean_mttd_s": mean([t.mttd_s for t in detected]),
        "p95_mttd_s": p95([t.mttd_s for t in detected]),
        "mean_mttr_s": mean([t.mttr_s for t in recovered]),
        "p95_mttr_s": p95([t.mttr_s for t in recovered]),
        "mean_ai_latency_ms": mean(ai),
        "p95_ai_latency_ms": p95(ai),
        "mean_mttr_incl_ai_s": mean(mttr_with_ai),
    }


def per_scenario(trials: list[TrialResult]) -> dict:
    out: dict = {}
    for t in trials:
        row = out.setdefault(t.scenario, {"trials": 0, "detected": 0, "root_cause_correct": 0, "recovered": 0})
        row["trials"] += 1
        row["detected"] += int(t.detected)
        row["root_cause_correct"] += int(t.detected and t.triage_category == t.scenario)
        row["recovered"] += int(t.recovered)
    return out


def misclassifications(trials: list[TrialResult]) -> list[dict]:
    return [
        {"scenario": t.scenario, "triage_category": t.triage_category, "seed": t.seed}
        for t in trials
        if t.detected and t.triage_category != t.scenario
    ]


def summarize_clean(clean: list[CleanResult]) -> dict:
    ticks = sum(c.service_ticks for c in clean)
    incidents = sum(c.incidents for c in clean)
    return {
        "clean_trials": len(clean),
        "trials_with_false_incident": sum(1 for c in clean if c.incidents),
        "false_positive_trial_rate": rate(sum(1 for c in clean if c.incidents), len(clean)),
        "false_incidents": incidents,
        "service_ticks": ticks,
        "false_incidents_per_1000_service_ticks": round(1000 * incidents / ticks, 2) if ticks else None,
    }


CAVEATS = [
    "Closed world: the failure simulator and the rule-based log signatures were written by the same author, "
    "so accuracy here shows the system works in a controlled environment, not in production.",
    "Ground truth is the injected scenario. Agents never see it; they reason from logs and metrics.",
    "Disruptive remediation steps were auto-approved by the evaluation harness. A person approves them in the product.",
    "MTTD and MTTR are simulated seconds (fake clock). AI latency is real wall-clock time. "
    "'MTTR incl. AI latency' adds the two.",
    "Detection is rule-based in every mode, so detection numbers do not differ between modes.",
    "Root-cause accuracy and recovery success are measured over detected trials only.",
    "The LLM column is only meaningful where 'LLM output used' is high; fallback runs reproduce the baseline.",
]


def _f(v, suffix="", pct=False) -> str:
    if v is None:
        return "n/a"
    return f"{v * 100:.1f}%" if pct else f"{v}{suffix}"


def render_markdown(report: dict) -> str:
    modes = list(report["modes"])
    rows = [
        ("Fault trials", "fault_trials", "", False),
        ("Detection rate", "detection_rate", "", True),
        ("Monitor category accuracy", "monitor_category_accuracy", "", True),
        ("Root-cause accuracy (triage)", "root_cause_accuracy", "", True),
        ("LLM output used (not fallback)", "llm_output_used_rate", "", True),
        ("Recovery success rate", "recovery_success_rate", "", True),
        ("Collateral incidents", "collateral_incidents", "", False),
        ("Mean MTTD (simulated)", "mean_mttd_s", " s", False),
        ("Mean MTTR (simulated)", "mean_mttr_s", " s", False),
        ("p95 MTTR (simulated)", "p95_mttr_s", " s", False),
        ("Mean AI latency (real)", "mean_ai_latency_ms", " ms", False),
        ("p95 AI latency (real)", "p95_ai_latency_ms", " ms", False),
        ("Mean MTTR incl. AI latency", "mean_mttr_incl_ai_s", " s", False),
    ]
    L = ["# SRE-Autopilot evaluation", "", f"Generated {report['generated_at']}", "",
         "| Metric | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for label, key, suffix, pct in rows:
        L.append(f"| {label} | " + " | ".join(_f(report["modes"][m]["summary"][key], suffix, pct) for m in modes) + " |")
    c = report["clean"]
    L += ["", "## False positives (no fault injected)", "",
          f"- Clean trials: {c['clean_trials']}, with a false incident: {c['trials_with_false_incident']} "
          f"({_f(c['false_positive_trial_rate'], pct=True)})",
          f"- False incidents per 1000 service-ticks: {_f(c['false_incidents_per_1000_service_ticks'])}"]
    for m in modes:
        L += ["", f"## Per scenario: {m}", "", "| Scenario | Trials | Detected | Root cause correct | Recovered |", "|---|---|---|---|---|"]
        for s, r in sorted(report["modes"][m]["per_scenario"].items()):
            L.append(f"| {s} | {r['trials']} | {r['detected']} | {r['root_cause_correct']} | {r['recovered']} |")
        mis = report["modes"][m]["misclassifications"]
        if mis:
            L += ["", "Misclassified: " + "; ".join(f"{x['scenario']} -> {x['triage_category']}" for x in mis)]
    L += ["", "## Caveats", ""] + [f"- {x}" for x in report["caveats"]]
    return "\n".join(L) + "\n"