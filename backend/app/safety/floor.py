"""Playbook floor: guarantees an LLM-proposed plan keeps a path to the category's escalation step.

Pure function. The appended step is still validated, approval-gated and re-validated at execution time.
"""

from app.ai.fallback import PLAYBOOK
from app.safety.catalog import CATALOG, MAX_STEPS


def apply_playbook_floor(
    category: str, proposed: list[tuple[str, str]]
) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (possibly extended proposal, actions that the floor added)."""
    playbook = PLAYBOOK.get(category) or []
    if not playbook:
        return list(proposed), []
    floor = playbook[-1]
    spec = CATALOG.get(floor)
    if spec is None or spec.read_only:
        return list(proposed), []          # nothing disruptive to guarantee for this category
    if any(action == floor for action, _ in proposed):
        return list(proposed), []
    kept = list(proposed)[: MAX_STEPS - 1]  # make room so the validator's step cap cannot drop the floor
    kept.append((floor, f"[playbook floor] escalation step for {category}; the model's plan had no path to it"))
    return kept, [floor]