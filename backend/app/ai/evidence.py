"""Evidence bundle given to the agents. Ids (M1, L1, L2...) let hypotheses cite what they rely on."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_DIGITS = re.compile(r"\d+")
MAX_MESSAGE_CHARS = 200
_LEVEL_RANK = {"FATAL": 0, "ERROR": 1, "WARN": 2}


@dataclass(frozen=True)
class EvidenceLog:
    id: str
    ts: str
    level: str
    message: str


@dataclass
class EvidenceBundle:
    incident_ref: str
    service: str
    detected_category: str | None   # the monitor's rule-based hint, NOT a confirmed fact
    severity_hint: str
    metrics: dict
    logs: list[EvidenceLog] = field(default_factory=list)

    @classmethod
    def from_parts(
        cls,
        *,
        incident_ref: str,
        service: str,
        detected_category: str | None,
        severity_hint: str,
        metrics: dict,
        logs: Iterable[tuple[str, str, str]],  # (ts, level, message), oldest first
    ) -> "EvidenceBundle":
        items = [EvidenceLog(f"L{i}", ts, level, message) for i, (ts, level, message) in enumerate(logs, 1)]
        return cls(incident_ref, service, detected_category, severity_hint, dict(metrics), items)

    def valid_ids(self) -> set[str]:
        return {"M1"} | {entry.id for entry in self.logs}

    def render(self, max_groups: int = 20) -> str:
        """Compact text for a small context window: repeated messages collapse into one line with a count."""
        lines = ["[M1] metrics: " + " ".join(f"{k}={v}" for k, v in self.metrics.items())]
        groups: dict[tuple[str, str], list] = {}
        for entry in self.logs:
            key = (entry.level, _DIGITS.sub("N", entry.message))
            if key not in groups:
                groups[key] = [entry, 0]
            groups[key][1] += 1
        ordered = sorted(groups.values(), key=lambda g: (_LEVEL_RANK.get(g[0].level, 3), -g[1], g[0].id))
        for first, count in ordered[:max_groups]:
            text = first.message.replace("\n", " ")[:MAX_MESSAGE_CHARS]
            lines.append(f"[{first.id}] {first.level} x{count}: {text}")
        if len(ordered) > max_groups:
            lines.append(f"({len(ordered) - max_groups} more log patterns omitted)")
        return "\n".join(lines)