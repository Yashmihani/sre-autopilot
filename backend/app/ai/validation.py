"""Evidence validation: model output may only rely on evidence that actually exists."""

from app.ai.evidence import EvidenceBundle
from app.ai.schemas import TriageReport


def validate_triage(report: TriageReport, bundle: EvidenceBundle) -> TriageReport:
    """Drop unknown evidence ids and cap unsupported hypotheses.

    Raises ValueError if NO hypothesis is supported by real evidence, so the caller falls back.
    """
    valid = bundle.valid_ids()
    caveats = list(report.caveats)
    hypotheses, any_supported = [], False
    for h in report.hypotheses:
        kept = list(dict.fromkeys(i for i in h.evidence_ids if i in valid))
        bad = [i for i in h.evidence_ids if i not in valid]
        if bad:
            caveats.append(f"Ignored {len(bad)} cited evidence id(s) that do not exist.")
        if kept:
            any_supported = True
            hypotheses.append(h.model_copy(update={"evidence_ids": kept}))
        else:
            caveats.append("A hypothesis cited no valid evidence; its confidence was capped at 0.3.")
            hypotheses.append(h.model_copy(update={"evidence_ids": [], "confidence": min(h.confidence, 0.3)}))
    if not any_supported:
        raise ValueError("no hypothesis is supported by the provided evidence")
    return report.model_copy(update={"hypotheses": hypotheses, "caveats": caveats[:5]})